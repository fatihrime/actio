# 0054. Texts are embedded by a model the models file names

- **Status:** accepted
- **Date:** 2026-12-09

## Context

Phase 4 has Actio answer from documents: a document is uploaded, read and cut into passages by the worker, and the passages that answer a question are found and given to the model with it. A passage is to be found by its meaning as well as by its words: a question put in other words than the passage's, or in another language, finds it all the same. That needs a vector for each passage and for each question, a list of numbers from one model, so that the passages whose vectors point nearest the question's are the ones that answer it.

The model the phase was planned with is `bge-m3`: it gives 1,024 numbers for a text, it is made for many languages, of which a Turkish question against an English passage was tried here (under [Measured](#measured)), and Ollama serves it with the text of the MIT license.

What the choice had to fit:

- **The models file says which models there are, and where each runs** ([ADR 0013](0013-the-models-on-offer-are-a-file.md)). Every entry of its `[models]` is a model people and programs chat with: it has a window, a longest answer and a price in the plans file, and is listed for people and at the developer gateway.
- **Only `actio.catalog` names a provider's own model, or builds a client for one** (ADR 0013). The rest of Actio gets what it needs from the catalog.
- **Ollama's native API can be told not to cut what it is sent; its OpenAI-compatible one can't:** [ADR 0007](0007-local-models-through-ollamas-native-api.md) found it of a chat's prompt, and the same was seen here of a text to embed.
- **A local server writes one answer at a time, and an answer waits at a gate in front of it** ([ADR 0023](0023-answers-that-wait-their-turn.md)); a model loaded ahead takes no place there ([ADR 0026](0026-models-loaded-ahead-of-the-first-question.md)).
- **What Ollama does with an embedding model,** measured before anything was built: under [Measured](#measured). In short: a text longer than the model holds is cut without a word unless the request says not to; an embedding doesn't wait for an answer the chat model is writing; and a chat model asked to embed answered an error and was loaded with another window afterwards, which its next question waited for.

## Options considered

**Where the file names the model:**

1. **One more entry of `[models]`.**
    - Con: every entry there is a chat model. It needs a price and a window, and it is listed for people and at the gateway, where a question to it could only fail.
2. **A setting,** in the environment, as the Ollama's address is.
    - Con: the model runs on a server the file describes, by its name there; a setting would name a model of the file's server from another place, and nothing would check the two together.
3. **A table of its own, `[embeddings]`:** a provider of the file, and the model's name on it. Chosen.

**What runs the model:**

1. **A library inside the API's process,** sentence-transformers or an ONNX runtime.
    - Con: hundreds of megabytes in the image, and a second place where models live, beside the servers that run the chat models.
2. **The model's server, through the model clients,** as for the chat models. Chosen.

**Which of Ollama's routes:**

1. **Its OpenAI-compatible route, `/v1/embeddings`,** through the adapter that speaks OpenAI's API, one adapter for Ollama and the cloud.
    - Con: it can't be told not to cut a text that is too long: it cut one to 2,048 tokens and answered 200, with `"truncate": false` in its request too.
2. **Its native route, `/api/embed`,** told so: `"truncate": false`. Chosen.

**A text too long for the model:**

1. **Cut by the server,** its default.
    - Con: a passage's end would be missing from the index, without a word, and could never be found.
2. **Refused whole.** Chosen, where the server can be told so, which is Ollama's native route: whoever embeds cuts first.

**The gate:**

1. **The provider's gate, as an answer passes it.**
    - Con: on Ollama an embedding doesn't wait for an answer under way, so behind the gate of one answer at a time it would wait for nothing, as long as the answer takes.
2. **No gate.** Chosen.
    - Con: an answer written beside a batch of texts is slower.

**The vectors' length:**

1. **A key `dimensions`, sent to the server,** which Ollama takes.
2. **None: the model's own length.** Chosen: the step that stores the vectors holds them to its column.

## Decision

**A table of its own in the models file, `[embeddings]`, names the model that turns texts into vectors, on one of the file's providers. The catalog hands the rest of Actio one `Embedder`, which sends the texts whole, sixteen a request, one request after another, through the model clients, past no gate.** Nothing calls it yet: the steps after this one do.

**The model clients** (`actio_llm`):

- **`Embeds`,** a protocol that can be checked at run time, which both adapters have: `embed(model, texts)`, answering `Embedded`, a vector for each text in the texts' order, and the tokens the server counted for the request, or `None`.
- **The rules both keep, written once** (`actio_llm.embedding`):
    - no texts send nothing, and get nothing;
    - one `str` in the place of the texts, which would be sent letter by letter, is a `TypeError`, and a text that is empty or white space alone a `ValueError`, named by its place and never quoted, both before anything is sent;
    - the answer is exactly one vector for each text, each a list of finite numbers, never `true` or `false`, all of one length, 1 at the least, or it is a `ProviderError` said by counts and places, never by a text or a number of a vector;
    - an adapter never cuts a text, and a server that can be told not to is told;
    - a request is given as long as a load ahead, the shorter of `Timeouts.first_event_s` and `Timeouts.answer_s`, from the moment it is sent, and never the small calls' `request_s`: `wire.request_json` takes a time for the whole call (`within_s`), after which it is a `ProviderUnavailableError`;
    - no error the adapters write themselves holds a text that was sent. A refusal is said in the server's own words, as a chat's is, and those may quote what the server was sent: a caller logs an error's kind, never its text.
- **`Ollama.embed`** asks the server what a model can do before the model is first sent texts: one without `embedding` among its capabilities is an `UnsupportedFeatureError`, and is sent none. The models that can are remembered until the server refuses a request of their texts, or fails at one: then, as one that couldn't, a model is asked about again before its next texts. A text too long says nothing of the model, nor does a server too busy. The request is `{"model", "input", "truncate": false, "keep_alive"}`: no `options`, no `dimensions`. A refusal that says "exceeds the context length", whether its status is 413 or 400, is a `ContextOverflowError`, and a chat's refusals are as they were: in Ollama 0.40.16's source only the routes that embed write those words.
- **`OpenAICompatible.embed`** posts to `/embeddings` the model, the texts and `"encoding_format": "float"`, and nothing of what the model is told about reasoning or signatures. The answer's entries are put in the texts' order by their `index`: every place once, or a `ProviderError`. A refusal is read as a chat's is. OpenAI's API has no member that tells a server not to cut a text, and none that says what a model can do: such a server refuses or cuts a text too long as it does by itself, and is sent the texts whatever model is named.
- **`actio-llm embed MODEL TEXT [TEXT ...]`** says each vector's length, from the second text on its cosine to the first, and what the server counted.

**The catalog** (`actio.catalog`):

- **`[embeddings]`** has `provider`, one of the file's, and `model`, its name there, and no other key. Left out, `CatalogFile.embeddings` is `None`. A provider that isn't in the file, a key missing, an empty model and a key nobody wrote are each one line, as the file's other mistakes are.
- **`Catalog.embedder`** is an `Embedder`, or `None` when the file names no model for it. On an Ollama it asks through the provider's one client, which the chat models use, so that their connections are shared; on a server that speaks OpenAI's API through an `OpenAICompatible` of its own over the provider's HTTP client, with the provider's times and nothing about reasoning. A provider only the table names gets its client as any provider does.
- **`await embedder.embed(texts)`** checks every text first, then sends `TEXTS_AT_ONCE`, 16, a request, one request after another, in order, never two of one call at once, and answers the vectors in the texts' order. A later request answered with vectors of another length is a `ProviderError`; an adapter's error passes through as it is.
- **It passes no gate, and is counted by no budget, breaker or provider's wait.** Nothing of it is logged.
- **`config/models.toml`** shows the table commented out: nothing reads documents yet, and a first start asks for no download that nothing uses. The cloud example and the end-to-end stack's file name none.

**The fake** (`actio_fakellm`): `POST /v1/embeddings` gives each text a vector made of its words alone, the same in every process and on every machine, each word adding at places and with signs taken from its SHA-256 digest. A word is counted in small letters, with Turkish's dotted and dotless i as one letter and a letter and its accent as one character, so that `İZMİR` and `izmir` are one word. So a test of a search can say beforehand which passage is nearest a question.

**Tests:** recorded exchanges of `bge-m3` on Ollama 0.40.16 (`packages/llm/tests/fixtures/ollama/embed*.json`): two texts embedded, a text too long, what the model can do, and a model the server hasn't got, each failing when the request changes. The tape answers what the model can do from its own cassette, as it answers the version check, so that the embedding's request is the one held. Written answers for the rest, both adapters: each wrong answer, each refusal, nothing sent for texts that can't be, the time, over a real connection for a server that takes longer than a small call. The catalog's, over in-process servers: both kinds, the batches, their order and that one is under way at a time, another length refused, no gate, and the provider's own time.

## Consequences

- **Easier:**
    - the steps after this one ask `catalog.embedder` for vectors, and get them in order or a typed error, whatever server runs the model;
    - another embedding model, or another server, is two lines of the models file;
    - a test of a search knows which passage is nearest before it runs, with the fake.
- **Harder:**
    - the model clients have a second kind of call to keep beside a chat, with recorded exchanges of their own;
    - an installation that reads documents has a second model to pull.
- **What it leaves:**
    - **nothing reads a status of the embedding model before its first use:** whether it is pulled, or its server answers, is learned by embedding, and the list of models says nothing of it;
    - **a text over the model's bound is refused on Ollama,** so whoever embeds cuts first: passages are cut far below it, and a long question is the searching step's to cut;
    - **a server that speaks OpenAI's API can be told neither not to cut nor asked what a model can do:** a text too long for its model is refused or cut as that server does by itself, without a word where it cuts, and whatever model the table names is sent the texts;
    - **a server's own words in a refusal may quote a text it was sent,** as a chat's may quote a question: nothing in the model clients takes them out;
    - **embeddings share the model's server with the answers,** past no gate, and slow an answer written beside a batch;
    - **a cloud provider's embedding route was never asked:** its limits on embeddings are not counted, `make preflight` doesn't look at `[embeddings]`, and the cloud example names none;
    - **a model that wants a prefix before a question or a passage,** as some embedding models do, has no way to be told one; `bge-m3` wants none;
    - **the developer gateway has no `/v1/embeddings`;**
    - **two calls of the embedder at once each send their own requests,** so two batches can be under way at once on one server.
- **How to reverse it:** take out `Catalog.embedder`, `Embedder`, `TEXTS_AT_ONCE` and the table `[embeddings]` from `actio.catalog`, `actio_llm.embedding` with `embed` of both adapters, `within_s` of `wire.request_json`, the command `actio-llm embed`, the fake's `/v1/embeddings`, the cassettes `embed*.json`, the commented table in `config/models.toml`, and the rule "texts are embedded only through `Catalog.embedder`" in `conventions/api/models.md` with its opening words in `apps/api/AGENTS.md`.

## Measured

On 2026-12-09, on a MacBook Pro (M1 Pro, 16 GB), with Ollama 0.40.16, `bge-m3` pulled that day (1.2 GB on disk), and the chat model `qwen3.5:4b-q4_K_M` loaded as Actio loads it, with a window of 8,192, by a script outside the repository. Each line was seen, not worked out, but for the rate, which is the batches' counts over their times, and where a line says it was read in Ollama's source.

- **What the model can do.** `POST /api/show` for `bge-m3`: `capabilities` `["embedding"]`; in `model_info`, `bert.context_length` 8192 and `bert.embedding_length` 1024. The chat model's capabilities are `completion`, `vision`, `tools` and `thinking`: no `embedding`.
- **An embedding.** `POST /api/embed` with `{"model": "bge-m3", "input": ["…"]}` answered 200 with `{"model": "bge-m3", "embeddings": [[…1024 numbers…]], "total_duration": …, "load_duration": …, "prompt_eval_count": 8}`. Each vector had length 1. The same text twice gave the identical vector. `input` as one string gave one vector too.
- **Speed.** The first request, with the model's load, took 1.14 s, of which the load 1.04 s; after that a short text took 18 to 23 ms, the middle of seven 20.6 ms. A passage of 2,096 characters was 490 tokens by the server's count; batches of 8, 32 and 64 such passages took 0.90 s, 3.65 s and 7.30 s, and one of 16, five times, 1.82 to 1.89 s: 8.8 passages a second at each of the four sizes.
- **In memory.** `ollama ps` said 689 MB, "100% GPU", and a context of 4,096, with no window asked for, though the model holds 8,192.
- **A text too long.** One text holds 2,048 tokens at the most.
    - With `"truncate": true`, the server's default, a longer one was cut without a word: `prompt_eval_count` 2048, and status 200.
    - With `"truncate": false` it was refused: HTTP 413 with `{"error":"the input length exceeds the context length"}` for texts of about 2,080 and 2,450 tokens, and the same body with HTTP 400 for three larger ones, of 4,900 to 9,800 tokens. A text of 1,954 tokens went through whole. Read in Ollama 0.40.16's source: the 400 is the server's own count of the text against the smaller of the model's own context length and the request's window (`server/routes.go`), the 413 what it makes of its runner's refusal (`llm/llama_server.go`), and only the routes that embed write those words.
    - A request that also sent `"options": {"num_ctx": 8192}` loaded the model anew with that window (`ollama ps` said 8192), still refused a text of about 7,300 tokens with 413, and the model loaded so was unloaded when the chat model was next loaded, seen once. So the request sends no `options` at all.
- **Beside the chat model.** With `bge-m3` at its default, both stayed in memory together, 3.4 GB and 689 MB. In two rounds from nothing loaded, an embedding, then the chat model's load, then an embedding, a question, and the chat model's load again, neither pushed the other out: the second embedding's `load_duration` was 3 ms and 1 ms, the question's load 2 ms and 0 ms.
- **While an answer is written.** A short text was embedded in 147, 35, 31 and 40 ms while the chat model wrote an answer: an embedding doesn't wait for the answer. A batch of 32 passages took 6.65 s beside the answer, where it took 3.65 s alone, and that answer, 423 pieces, took 18.4 s where it took 15.3 s alone: 32.8 tokens a second, for 39.6. Three batches of 16 passages, one after another beside another such answer, took 3.25, 3.29 and 3.31 s each, and that answer 19.8 s, 30.7 tokens a second.
- **A chat model asked to embed.** `POST /api/embed` with the chat model's name answered HTTP 501, ``{"error":"This server does not support embeddings. Start it with `--embeddings`"}``, after 1.4 s, both times it was tried. Afterwards `ollama ps` showed the chat model loaded with a window of 4,096 in the place of 8,192, both times, and `bge-m3` gone the first time and still there the second. The second time a question was asked next: its load took 1.37 s, where the question before the request had waited 4 ms for its own. Through the adapter, the same name is refused before it is sent, and `ollama ps` showed both models as they were.
- **Odd inputs.** `"input": []` and `"input": ""` answered 200 with `"embeddings": []` and no counts; `[""]` answered one vector, of 2 tokens; no `input` at all answered 200 with none; a model the server hasn't got answered 404, `{"error":"model 'no-such-model' not found"}`.
- **A shorter vector.** `"dimensions": 256` gave 256 numbers, of length 1; 2048 was refused with 400. Actio sends no `dimensions`.
- **Ollama's OpenAI-compatible route.** `POST /v1/embeddings` with `{"model", "input": ["one", "two"]}` answered `{"object":"list","data":[{"object":"embedding","embedding":[…],"index":0},{…,"index":1}],"model":"bge-m3","usage":{"prompt_tokens":6,"total_tokens":6}}`. It takes `"encoding_format": "float"`; an empty list is a 400 (`invalid input`, `invalid_request_error`), and a model it hasn't got a 404 (`not_found_error`). A text of about 2,450 tokens, and one of about 7,300, were each answered 200 with `"prompt_tokens": 2048`: cut without a word, and the same with `"truncate": false` in the request. `OpenAICompatible.embed`, asked through this route once with the two sentences of the next line's last figure, answered two vectors of 1,024 numbers with the same cosine and the same count of tokens, 23, as `Ollama.embed` gave for them, and `ModelNotFoundError` for a model the server hasn't got. No cloud provider was asked anything.
- **Meaning across languages.** A Turkish question against the English passage that answers it: a cosine of 0.631; against another passage of the same page, 0.504; against an unrelated sentence, 0.208. Through `actio-llm embed`, a sentence in English and the same in Turkish: 0.777.
- **The model's license.** `POST /api/show` for `bge-m3` answers the text of the MIT license.

## Revisions

### 2026-12-10: the shipped file names the model, and the embedder has its first caller

The worker embeds the passages of each document now, through `Catalog.embedder` ([ADR 0057](0057-a-documents-passages-are-embedded-a-batch-a-job-and-compared-without-an-index.md)): "Nothing calls it yet", in the decision, no longer holds. With it, `config/models.toml` names `[embeddings]`, `bge-m3` on its Ollama, where it showed the table commented out, and documents need `ollama pull bge-m3`: an installation whose file names no model that embeds keeps no documents. The cloud example names the same model on its Ollama, and the end-to-end stack's file the fake, where both named none. What is sent is cut first, as "What it leaves" asks of whoever embeds: what is embedded of a passage is written out as NFKC and cut at 1,600 characters. The embedder is called as this record decided: past no gate, by one worker, one batch of 64 passages at a time. The rest of this record stands.
