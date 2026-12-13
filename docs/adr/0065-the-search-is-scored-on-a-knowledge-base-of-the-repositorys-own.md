# 0065. The search is scored on a knowledge base of the repository's own, from vectors recorded in it

- **Status:** accepted
- **Date:** 2026-12-12

## Context

A turn answers from the documents attached on its branch: each is read and cut into passages, each passage embedded, and a question searched among them by its vector and by its words, the rankings fused, six passages shown to the model ([ADR 0056](0056-a-document-is-read-in-a-process-of-its-own-and-cut-into-passages.md), [ADR 0057](0057-a-documents-passages-are-embedded-a-batch-a-job-and-compared-without-an-index.md), [ADR 0058](0058-a-turn-answers-from-the-documents-attached-on-its-branch.md) and its revision "a question that follows others is searched with them too"). ADR 0058 left the words' ranking, the weights of a follow-up's rankings and the number shown to "the retrieval eval (4a-6)", on the product's own knowledge base.

What was known, read on 2026-12-12:

- **Every figure came from probes outside the repository:** two made-up handbooks of a bicycle maker, one in English and one in Turkish, 244 passages each, 30 models of 8 sections each, every section one passage of at most 286 characters with 29 near twins, and 480 questions that each named their model (ADR 0058, "Measured"). There the vectors alone put the right passage first 0.979 and 0.992 of the time, the fusion with `ts_rank` 0.750 and 0.879, and every way had it among the six; a follow-up that doesn't name its model had its section among the six 0.779 and 0.846 of the time with the search as built (the revision's "Measured"). ADR 0058 said itself that those handbooks "are easy for the vectors, and say nothing of documents whose passages are longer".
- **Nothing in the repository said how often the search finds the right passage,** nor held it: the API's tests of the search use the fake model's vectors, made of a text's words alone, to say which passage is nearest, not whether the right one is found.
- **What a search is made of:** `reading.read` starts the reader in a child process and returns the passages; `embedding.as_embedded` says what is embedded of a passage and of a question; `search.asked_with`, `search.asked_after`, `search.by_vectors`, `search.by_words`, `search.fused` and `search.find` are the search, given document ids and texts with their vectors; `actio.api.turns._embedded` makes a turn's texts, which would bring the web framework into whatever imported it.
- **The model that embeds,** `bge-m3` on Ollama, 1.2 GB, which CI doesn't have: the API's tests run with the fake model alone.
- **CI's main job** was at 21.5 of its 25 minutes: a suite may add seconds, not a minute.
- **The commit hook refuses a file of 500 kB,** a vector is 1,024 numbers, and Postgres keeps each as 4 bytes.
- **The repository's rules:** fictional data only, written from scratch, and no new dependency. The support bot of a later phase is to answer from a knowledge base of Velora Cycles, the repository's demo company.

## Options considered

**What is run:**

1. **A search of the eval's own,** written again apart from the product's.
    - Con: it scores the copy, which can part from the product without a test failing.
2. **The running stack, through HTTP:** documents uploaded, questions asked as turns, the passages read from each turn's record.
    - Con: a stack, its worker and a model that answers every question, minutes a run, and nothing of it in CI.
3. **The product's own code, in the eval's process:** the reader, what is embedded and the search, on a database of the eval's own, with the model that embeds replaced by its recorded vectors. Chosen.
    - Con: the upload, the queue and the worker's jobs are not run, and the eval writes each document as a test writes a ready one.

**Where the vectors come from in CI:**

1. **The fake model's,** made of a text's words alone.
    - Con: they measure nothing of meaning, so the figures would say nothing of the search a person meets.
2. **The model, pulled in CI** and asked for every text.
    - Con: 1.2 GB to download and some 400 texts to embed on a CPU, in a job near its limit.
3. **Recorded in the repository,** by a run with the model, and replayed. Chosen.
    - Con: a change to what is embedded must be recorded again, on a machine with the model; the run refuses a text without a vector, so that stale vectors are never scored.

**How the vectors are kept:**

1. **JSON,** a list of numbers a text.
    - Con: some 10 bytes a number as text, four times what Postgres keeps, and files over the hook's bound all the same.
2. **Binary files of float32, keyed by the SHA-256 of each text,** sorted, split by the digests' first hexadecimal digits. Chosen: 4 kB a vector, what Postgres keeps of it, read back exactly; the same texts write the same bytes whatever their order, a text added changes one file, until a file would pass the bound and all are named by a digit more, and the standard library reads them.

**What a hit is:**

1. **The passage in the question's own language.**
    - Con: a model shown the twin in the other language is shown the answer, and the search ranks both languages' passages together.
2. **A passage under the question's section, in either language.** Chosen, as ADR 0058's probe counted: a section cut into several passages is found by any of them.

**What CI holds:**

1. **The committed results, exactly.**
    - Con: a distance is a sum of floats that Postgres makes, and nobody has measured that another processor's sum agrees to the last bit: a tie broken otherwise would fail a test that nothing in the code changed.
2. **Floors alone.**
    - Con: the committed table could say more than the code does, as long as the floors hold.
3. **Floors, and the committed results within one question** in every figure of every row. Chosen.

**Where the knowledge base lives:**

1. **Generated** by a script, as the probes' handbooks were.
    - Con: sections all of one length and form, easier than help pages, and nothing for the support bot to answer from.
2. **In the repository, written by hand,** `evals/retrieval/kb/velora/`, five help pages in English and their twins in Turkish. Chosen.

## Decision

**`make eval-retrieval` scores the product's own search on a knowledge base of the repository's own, Velora Cycles' help pages in English and Turkish, with 60 questions asked in both languages, from vectors of `bge-m3` recorded in the repository; CI holds floors of the product's search, and the committed results within one question.**

1. **Where:** `evals/retrieval/`, beside the coding-agent eval and written the same way, run from the root as `uv run python -m evals.retrieval` (`make eval-retrieval`). Not a workspace member; no new dependency.
2. **The knowledge base,** `kb/velora/<language>/`: five Markdown documents a language, the Turkish ones the twins of the English, the same sections in the same order with the same facts, the models, warranty and returns, service and maintenance, orders and delivery, and e-bikes; most sections one passage, two or three a document longer on purpose; no fact in two sections; each saying, under its title, that the company is fictional.
3. **The questions,** `questions.toml`: 36 clear, 10 exact, whose only handle is a code, and 14 follow-ups, each with the questions before it; each with its section in each language, by document and heading path.
4. **What a run does:** every document read by `reading.read`, its kind told by `documents.kind_of`; a database of the run's own, migrated by `schema.upgrade`, with one account and each document `ready`, its id a `uuid5` of its path, so that a tie is broken the same way every run; every question searched among all the documents of both languages, with the texts a turn's route makes (`search.asked_with`, and `search.asked_after` with the questions before it, newest first, `QUESTIONS_BEFORE` at the most), written again with `actio.knowledge.search` and held to `actio.api.turns._embedded` by a test; three ways, each cut to `SHOWN_AT_MOST`: `both`, `search.find`; `vectors`, `search.fused` of the rankings by vectors; `words`, of the rankings by words.
5. **The scoring:** a question's rank is the place of the first passage under its section in either language, or none; recall@1, @3 and @6, and the MRR; a row for each language, kind and all kinds, and way.
6. **The vectors:** replayed from `vectors/<model>/`, the model the models file's `[embeddings]` names, read with `scripts.preflight` as the agent eval reads the file; a text without one ends the run in one line, which says how many and names the first. `--record` embeds every text with `Catalog.embedder`, so on Ollama through the product's own client, refuses another length than `VECTOR_LENGTH`, and writes the store anew. A vector is its text's SHA-256 digest and 1,024 little-endian float32, the files split by the digests' first hexadecimal digits, as few as keep each under 400 kB; `index.json` says the model, its provider, the length, the day and the note.
7. **Postgres:** `--postgres URL`, or a throwaway container of the image `compose.yaml` pins, published on 127.0.0.1 alone, its data in memory, its password the run's own, named before it starts and removed by that name at the end, whatever happened, a signal included. On either, a database of the run's own, dropped at the end; a drop that fails is never said in the place of what ended the run, and no line of a failure holds the address's password, which libpq quotes whole when it can't read an address.
8. **Results:** `results/<model>.json`, keys sorted, nothing that changes between two runs of the same vectors; `RESULTS.md`, from every results file and nothing else, which the eval's page on the site includes.
9. **Floors:** constants of the eval's code, for the product's search in each language over all kinds, recall@6 and MRR, each the measured figure less 0.05, rounded down to a multiple of 0.05. A run below one says which and by how much, and ends with status 1, and so does a run that searched no question of a language that has floors.
10. **CI:** `evals/retrieval/tests`, with Docker and no model: one scored run shared by the tests that need one, the floors, the committed results within one question, the table byte for byte, the store holding exactly what a run asks, the knowledge base and the questions sound, the mechanics on a knowledge base of the test's own with the fake model's vectors, the route's texts, the arithmetic, the command line, the throwaway Postgres, gone also when a signal stopped the run while it was up, how a run is stopped, and the run's own database.

## Consequences

- **Easier:**
    - how often the search finds the right section, for each kind of question and language, is a run of seconds, and a change to the reader, the cut, what is embedded or the search is held against it in CI;
    - the steps ADR 0058 left, the words' ranking, the follow-ups' weights, the number shown, have figures to be decided on;
    - the support bot of a later phase has a knowledge base to answer from.
- **Harder:**
    - **a change to what is embedded,** to the reader, the cut, the knowledge base or the questions, is recorded again on a machine with the model, and its store, results and table committed with it;
    - **a question is written twice,** in both languages, and its section checked to be the only one that answers it;
    - **the store is 1.6 MB of binary files** in the repository, rewritten whole by a recording.
- **What it leaves:**
    - **the embedding comparison, the search's settings and the answers** are steps of their own that stand on this eval: another model that embeds; the words' ranking, the weights of a follow-up's rankings, and a floor for questions that aren't about the documents; stuffing whole documents against retrieving passages, and the instructions' wording;
    - **no answer is asked for,** and nothing says how a model uses the passages it is shown;
    - **a knowledge base of some 245 passages is easier than a large one:** the product searches up to 20,000 for one answer;
    - **Markdown alone:** no PDF or Word file is read;
    - **the questions were written by the same hand as the knowledge base,** and every one of them is about it;
    - **the upload, the queue and the worker's jobs are not run:** the eval writes each document ready, as the API's tests do.
- **How to reverse it:** take out `evals/retrieval/`, the target `eval-retrieval` in the `Makefile` with its name in `.PHONY`, `evals/retrieval/tests` from pytest's `testpaths` and its row in the tests' table of `docs/development.md`, the page `docs/guides/retrieval-eval.md` with its entry in `zensical.toml`, the section "The retrieval eval" in `docs/development.md`, and the rows that name the eval in `AGENTS.md` and `docs/index.md`.

## Measured

On 2026-12-12, on the development machine, an M1 Pro with 16 GB, with Ollama 0.40.16 and `bge-m3`, by the eval as built.

**The knowledge base:** 5 documents of 122 passages in English and 5 of 123 in Turkish, 245 in all; 60 questions asked in each language, 393 texts to embed with the second texts of the follow-ups.

**The final run** (`results/bge-m3.json`):

| Language | Kind | Way | Questions | Recall@1 | Recall@3 | Recall@6 | MRR |
|---|---|---|---|---|---|---|---|
| `en` | all | `both` | 60 | 0.667 | 0.867 | 0.917 | 0.762 |
| `en` | all | `vectors` | 60 | 0.900 | 0.950 | 0.983 | 0.928 |
| `en` | all | `words` | 60 | 0.367 | 0.500 | 0.683 | 0.463 |
| `en` | clear | `both` | 36 | 0.694 | 0.917 | 0.944 | 0.797 |
| `en` | clear | `vectors` | 36 | 0.917 | 0.972 | 0.972 | 0.940 |
| `en` | clear | `words` | 36 | 0.361 | 0.556 | 0.750 | 0.487 |
| `en` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.933 |
| `en` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `en` | exact | `words` | 10 | 0.800 | 0.800 | 0.900 | 0.825 |
| `en` | follow-up | `both` | 14 | 0.429 | 0.643 | 0.786 | 0.548 |
| `en` | follow-up | `vectors` | 14 | 0.786 | 0.857 | 1.000 | 0.848 |
| `en` | follow-up | `words` | 14 | 0.071 | 0.143 | 0.357 | 0.142 |
| `tr` | all | `both` | 60 | 0.700 | 0.933 | 0.983 | 0.813 |
| `tr` | all | `vectors` | 60 | 0.917 | 0.933 | 1.000 | 0.937 |
| `tr` | all | `words` | 60 | 0.433 | 0.600 | 0.650 | 0.512 |
| `tr` | clear | `both` | 36 | 0.722 | 0.944 | 1.000 | 0.831 |
| `tr` | clear | `vectors` | 36 | 0.944 | 0.972 | 1.000 | 0.959 |
| `tr` | clear | `words` | 36 | 0.389 | 0.639 | 0.667 | 0.496 |
| `tr` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.933 |
| `tr` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `tr` | exact | `words` | 10 | 0.800 | 0.900 | 1.000 | 0.867 |
| `tr` | follow-up | `both` | 14 | 0.500 | 0.857 | 0.929 | 0.681 |
| `tr` | follow-up | `vectors` | 14 | 0.786 | 0.786 | 1.000 | 0.833 |
| `tr` | follow-up | `words` | 14 | 0.286 | 0.286 | 0.357 | 0.298 |

**The floors** set from it: English recall@6 0.85 and MRR 0.70, Turkish 0.90 and 0.75.

**In every row the product's search puts the section first less often than its own ranking by vectors does alone, and its MRR is lower.** Over all kinds the section was first 0.667 of the time against 0.900 in English, and 0.700 against 0.917 in Turkish; among the six, 0.917 against 0.983 and 0.983 against 1.000. In one figure of one row the fusion is ahead: the Turkish follow-ups' recall@3, 0.857 against 0.786. Where each question's section stood in each ranking the search fuses, by a look with the product's own `by_vectors` and `by_words`, each its first 20:

- **the ranking by words gave its full 20 passages** for every one of the 60 English questions, and for 52 of the 60 Turkish ones: it takes a passage that holds any word of the question, and its configuration, `simple`, drops no word;
- **of the 92 questions that are no follow-up,** the section was first by vectors for 43 in English and 44 in Turkish. Where it was among the 20 by words as well, 40 in each language, the fusion put it first for 34 of the 40. Where it wasn't, three in English and four in Turkish, the fusion had it fifth, not among the six, and third, and third, sixth, third and fourth: never first. That is the fusion's arithmetic: a passage both rankings hold scores 2/80 at the least, and one that a single ranking holds 1/61 at the most, so every passage of both comes before the first of one alone.

What to do about the words' ranking is not decided here: ADR 0058 left it to this eval, and the step that follows decides it on these figures.

**What the product's search missed,** six questions of 120, five in English. Each was read, and is a fair question; its section's place in each ranking, of 20:

- `worn-pads-for-free` (English): whether worn brake pads are replaced for free, which the warranty's exclusions answer. 19th by vectors, 4th by words; the service page's brake pads came first;
- `in-stock-how-many-days` (English): how many days a bike in stock takes to arrive. First by vectors, not among the 20 by words;
- `ondra-heaviest-rider` (English): a follow-up after a question about a puncture and one that names the Ondra. 8th by the question's vectors, first by the second text's, in neither ranking by words;
- `minik-20-price` (English): a follow-up after a question about the Ankara shop and one that names the Minik 20. 13th and 5th by the vectors of its two texts, in neither ranking by words;
- `bavo-price-after-two` (English and Turkish): a second follow-up in a row, "And how much would I pay for it?", two questions after the one that names the Bavo. Not among the 20 by the question's own vectors, second in English and first in Turkish by the second text's, in neither ranking by words.

By vectors alone every follow-up had its section among the six, in both languages.

**How long a run took:** with `--record`, 21.4 to 22.0 s, the model's load included, which `ollama ps` showed loaded afterwards, 689 MB, "100% GPU", a context of 4,096, where nothing was loaded before; from the recorded vectors, 7.0 s, the throwaway container's start included. The eval's own tests, 58, in 13.2 to 13.5 s, three containers started among them: the tests' Postgres and the two throwaway ones.

**Recorded twice.** The figures above are the second recording's, made after the review, which changed four passages and one question: the knowledge base had named two marks, a maker's for a rim brake and a group's for a wireless link, and names no real brand now; two Turkish wordings were corrected; and one follow-up had carried its subject, "What does it cost with the cover for rain?", which only the Bavo's section speaks of, and asks "And how much would I pay for it?" now. That question is the two misses of `bavo-price-after-two`: with the first recording the product's search missed four questions of 120, all in English. A second run of the recording wrote the same bytes.

**Not measured:** whether another processor than this machine's gives the same figures, which is why CI holds them within one question and not exactly; and how long the suite takes in CI.

## Revisions

### 2026-12-12: the eval scores other models that embed

This record left "the embedding comparison", another model that embeds, to a step of its own that stands on this eval, and the eval as built scored one model, the one the models file's `[embeddings]` table names, sent nothing before a text, and refused every length but 1,024 (decision 6). A comparison needs more: the makers of other models say what to send before a question, before a passage or both (a prefix), which the models file has no key for, and some models give shorter vectors than the 1,024 numbers a passage keeps. So what no longer holds: under decision 6, that the vectors scored are the models file's model's alone, that `--record` "refuses another length than `VECTOR_LENGTH`", that a vector is "1,024 little-endian float32", and that `index.json` says "the model, its provider, the length, the day and the note"; under decision 8, `results/<model>.json` for every results file; and under "What it leaves", the comparison as a step to come. The rest of this record stands: the knowledge base, the questions, what a run does, the scoring, Postgres, and what CI holds of the models file's model.

**Where a run's prefixes are said:**

1. **Arguments of the command line,** a prefix for questions and one for passages.
    - Con: a prefix can hold a newline and bars, which `make eval-retrieval args="…"` can't carry readably, and nothing but a run's results file would say what each model was sent.
2. **Keys of the models file's `[embeddings]` table.**
    - Con: the table is the product's, which sends no prefix and has no key for one ([ADR 0054](0054-texts-are-embedded-by-a-model-the-models-file-names.md)): a key the product doesn't read would say it sends what it doesn't.
3. **A file of the eval's own,** `evals/retrieval/compared.toml`, a run an entry, with a comment above each model's runs that says where its prefix is from. Chosen.

**A vector of another length than a passage keeps:**

1. **Refused, as built.**
    - Con: a model whose vectors are shorter can't be compared at all.
2. **A shorter one padded with zeros where it is handed to the search,** the store keeping the model's own numbers, **and a longer one refused,** since a passage's column, `vector(1024)`, can't hold it. Chosen: zeros at the end change neither a dot product nor a norm, so no cosine distance, by which the search compares.
    - Con: a model of more than 1,024 numbers can't be scored, but with its vectors cut, which changes its distances, or a column of another length, which is the product's.

**Where a run compared keeps its vectors:**

1. **Committed,** beside `bge-m3`'s.
    - Con: some 1.2 to 1.6 MB of binary files a run, written anew by every recording, for runs that nothing in CI scores.
2. **On the machine that recorded them,** in a folder that `.gitignore` names, with its results file alone committed. Chosen.
    - Con: nothing in CI scores a run compared again, and its results are true of the code, the knowledge base and the questions of the day its file says: a change to any of them leaves its figures as they were until it is recorded again.

**The floors:**

1. **Every run held to them.**
    - Con: they were set from `bge-m3`'s figures, as what the product's search must keep; a run compared is a candidate, and finding one below them is what a comparison is for.
2. **The models file's model alone held to them;** a run compared says that it isn't, and ends with status 0. Chosen.

**Decision: a run of `compared.toml`, asked with `--compared NAME`, scores another model that embeds, or the same with prefixes, on the provider the models file's `[embeddings]` names, in the place of the models file's model; each text is sent after the run's prefix and its vector kept under the text alone; a vector shorter than a passage keeps is padded with zeros where it is searched, and a longer one refused; a run compared keeps its vectors out of the repository, its results file is committed, and it isn't held to the floors.**

- **The runs** (`evals.retrieval.compared`): `compared.toml` holds `[[run]]` entries of `name`, `model`, `question_prefix` and `passage_prefix`, each prefix `""` when left out. `read_runs` says a mistake in one line, as `questions.toml` is read: a file that isn't TOML, a key other than those, one missing or of another kind, a name not of 1 to 100 letters, digits, dots, dashes and underscores beginning with a letter or a digit, so never `..`, a model that is blank or of more than 200 characters, once the white space at its ends is taken away, as the models file holds a model's name, and a name twice, whatever its letters' case. The file holds twelve runs: each of `snowflake-arctic-embed2`, `qwen3-embedding:0.6b`, `embeddinggemma`, two builds of `embeddinggemma-2:270m` and `nomic-embed-text-v2-moe`, without a prefix and with the one its maker's model card says, read on 2026-12-12.
- **`--compared NAME`** (`runner.compared_run`): the run of that name, or one line that lists the names the file has (`compared.named`); a run whose name is that of the models file's model's results file (`results.file_name_of`), whatever its letters' case, which a file system may not tell apart, is refused, since it would write over it; and a run of the models file's own model whose results file is already a run compared's is refused the same way. The models file is read as before, and the run's model asked in the place of its `[embeddings]` model, on the same provider, through `Catalog.embedder`. `runner.run` takes `compared_file` and `compared_vectors_folder`, as it takes the questions, so that tests name their own. Without `--compared`, a run is as it was: the models file's model, sent nothing before a text.
- **A recording** (`compared.sent`): each text a question is searched with, its own and a follow-up's second text, is sent after `question_prefix`, what is embedded of each passage after `passage_prefix`, and each vector kept under the text without its prefix, so that the store's keys, the replay and the search by words, which is asked with a question's own text, are as before. A text that is both a passage's and a question's, where the two prefixes differ, would have two vectors under one key: one line, nothing recorded. A model's vectors are kept as long as it makes them; one longer than `VECTOR_LENGTH` is one line, nothing written.
- **The store's index** (`store.About`) says `question_prefix` and `passage_prefix`, and an index without them, or with one that is no string, isn't a store's. `vectors/bge-m3/index.json` says `""` for each, its sixteen `.bin` files unchanged. A store recorded with other prefixes than the run's, or of vectors longer than a passage keeps, is one line at a run, with nothing scored.
- **The search** (`searching.padded`): a vector shorter than `VECTOR_LENGTH` is given zeros after its own where it is handed to the search, a passage's and a question's alike.
- **Where a run compared's vectors are:** `evals/retrieval/vectors-compared/<name>/` (`runner.COMPARED_VECTORS`), which `.gitignore` names. The models file's model's stay in `vectors/<model>/`, committed.
- **The results** (`evals.retrieval.results`): a results file is named by its run, `results/<run>.json`, which for the models file's model is its name as a file's, as before, and says `run`, `compared`, and under `model` `length`, `question_prefix` and `passage_prefix`, without which `results.read` refuses it. The table, still written from the results files alone, has the models file's model's section first, then the runs compared by their names, each saying its vectors' length, padded or not, and what its model was sent, each prefix a JSON string in code, so that a newline and a space at its end are seen; and with two files or more a summary before them, a row for each run and language over all kinds of question, recall@1, recall@6 and MRR by `vectors` and by `both`.
- **The floors:** a run compared isn't held to `scoring.FLOORS`: its last line says that they are the floors of the product's search with the models file's model, and it ends with status 0. A run of the models file's model is held as before.
- **CI** holds what it held of the models file's model: the floors, the committed results within one question, the store. Of a run compared's results file, that it is one a run wrote, and that `RESULTS.md` is the table of the committed files.
- **Tests,** with the fake model: the committed `compared.toml` read as written, a file of the test's own too, and each mistake in it one line (`evals/retrieval/tests/test_compared.py`); a name the file doesn't have, which lists those it has, and one that is the models file's model's, in its case or another, refused, and the models file's model refused where its results file is a run compared's; the model asked being the run's, read from the models file the catalog is built of; after a recording through the fake model, a question's, a follow-up's second text's and a passage's vectors the fake's of the text after its prefix, every key a text's without it, and the search by words not finding, for a question, the passage that holds its prefix's words; the index's prefixes written and read back, and an index without them or with one of another kind refused; a store with other prefixes than the run's, both, either alone, or the two the other way round, one line, no results written, and so a store of another model than the run names; a text that is a passage's and a question's, through the runner, recording nothing; a store of vectors of 256 numbers scored, each question's ranking by vectors the ranking by cosine distance worked out by the test from the vectors as they were recorded, and a recording of 256 kept at 256; a recording of 1,025 writing nothing, and a store of 1,025 one line; a run compared kept in its own folder, its results file saying its run, model, length and prefixes, ending with status 0 below floors that end the same model's run as the models file's with 1; a results file without `run`, `compared` or one of the three new members refused; the table of two files and more with its summary, the models file's model first and the runs compared by their names, and of one file without it (`test_results.py`); `.gitignore` naming the compared vectors' folder, read from its text.

**What it leaves:**

- **which model the product embeds with:** the runs' figures are for a record of its own to decide on;
- **the product sends no prefix:** a prefixed run's figures are what the product would have only once it sent the same, which is a change to the product and its models file;
- **a model of more than 1,024 numbers** can't be scored;
- **a run compared is not scored again in CI,** and its figures are those of its day's code and content.

**Measured,** on 2026-12-12, on the development machine, with Ollama 0.40.16:

- **The twelve runs, recorded and scored:** their figures, and what they decide, are [ADR 0066](0066-the-model-that-embeds-stays-bge-m3-after-a-comparison-on-the-retrieval-eval.md)'s. A recording took 12.8 to 23.0 s, the model's load included, and a run from recorded vectors 4.6 to 5.1 s. A run's store is 1.2 MB of files for vectors of 768 numbers and 1.6 MB for 1,024, 16 MB for the twelve.
- **The shipped model's figures didn't move:** a run of `bge-m3` from its committed vectors wrote the rows it wrote before this revision, and its sixteen files of vectors have the bytes they had.
- **The padding and the prefixes, against a script outside the repository** that was written before any of this was built: it sent the same prefixes through the product's client, padded each vector with zeros itself, and scored by the eval's search. Its 24 rows of four figures agreed with the results file of each of the thirteen runs, `bge-m3`'s among them, in every figure.
- **In CI,** the run of 2026-12-12 that first scored the committed vectors on another processor than the development machine's passed: its figures were within one question of the committed ones in every row, which is what the test holds. Whether they were the same to the last place was not read.

### 2026-12-12: the floors rise with the search

What no longer holds, under "Measured": "**The floors** set from it: English recall@6 0.85 and MRR 0.70, Turkish 0.90 and 0.75"; the final run's table, as the figures of the product's search of today, its rows by `vectors` and by `words` of the Turkish follow-ups among them, which the fusion's constant moved (below); with it, "In every row the product's search puts the section first less often than its own ranking by vectors does alone, and its MRR is lower", which was true of that run and is of three of today's eight rows, the English questions by a code and the Turkish ones over all kinds and the clear ones among them; "What to do about the words' ranking is not decided here: ADR 0058 left it to this eval, and the step that follows decides it on these figures"; and "What the product's search missed, six questions of 120, five in English"; and under "What it leaves", the search's settings as a step to come, "the words' ranking, the weights of a follow-up's rankings, and a floor for questions that aren't about the documents". [ADR 0058](0058-a-turn-answers-from-the-documents-attached-on-its-branch.md)'s revision "the vectors lead, and the words re-rank what they found" decided them on these figures, and no floor for those questions: the rankings are fused with the constant 10, a ranking by vectors weighing four times one by words, the words' ranking kept. The rule the floors are set by, decision 9, stands, and so does the rest of this record.

**The floors,** by that rule, from the figures of the product's search below: English recall@6 0.983 and MRR 0.944, so 0.90 and 0.85; Turkish 1.000 and 0.929, so 0.95 and 0.85 (`scoring.FLOORS`). The fusion as it was is below them: its English MRR, 0.762.

**What the product's search misses now,** one question of 120: `worn-pads-for-free`, in English, 19th by vectors and 4th by words, which it missed before too.

**The results:** nothing was recorded again, and `vectors/bge-m3/` keeps its bytes. The runner wrote `results/bge-m3.json` again from them, and the twelve runs compared again from their vectors on the machine that recorded them, and `RESULTS.md` from the thirteen files: only their figures moved. [ADR 0066](0066-the-model-that-embeds-stays-bge-m3-after-a-comparison-on-the-retrieval-eval.md) compared the models that embed by the fusion as it was, and its revision of this day has the runs as they are scored now.

**The final run** (`results/bge-m3.json`), with the fusion of ADR 0058's revision:

| Language | Kind | Way | Questions | Recall@1 | Recall@3 | Recall@6 | MRR |
|---|---|---|---|---|---|---|---|
| `en` | all | `both` | 60 | 0.917 | 0.967 | 0.983 | 0.944 |
| `en` | all | `vectors` | 60 | 0.900 | 0.950 | 0.983 | 0.928 |
| `en` | all | `words` | 60 | 0.367 | 0.500 | 0.683 | 0.463 |
| `en` | clear | `both` | 36 | 0.944 | 0.972 | 0.972 | 0.958 |
| `en` | clear | `vectors` | 36 | 0.917 | 0.972 | 0.972 | 0.940 |
| `en` | clear | `words` | 36 | 0.361 | 0.556 | 0.750 | 0.487 |
| `en` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.950 |
| `en` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `en` | exact | `words` | 10 | 0.800 | 0.800 | 0.900 | 0.825 |
| `en` | follow-up | `both` | 14 | 0.857 | 0.929 | 1.000 | 0.905 |
| `en` | follow-up | `vectors` | 14 | 0.786 | 0.857 | 1.000 | 0.848 |
| `en` | follow-up | `words` | 14 | 0.071 | 0.143 | 0.357 | 0.142 |
| `tr` | all | `both` | 60 | 0.883 | 0.967 | 1.000 | 0.929 |
| `tr` | all | `vectors` | 60 | 0.900 | 0.950 | 1.000 | 0.930 |
| `tr` | all | `words` | 60 | 0.433 | 0.600 | 0.650 | 0.513 |
| `tr` | clear | `both` | 36 | 0.917 | 1.000 | 1.000 | 0.954 |
| `tr` | clear | `vectors` | 36 | 0.944 | 0.972 | 1.000 | 0.959 |
| `tr` | clear | `words` | 36 | 0.389 | 0.639 | 0.667 | 0.496 |
| `tr` | exact | `both` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `tr` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `tr` | exact | `words` | 10 | 0.800 | 0.900 | 1.000 | 0.867 |
| `tr` | follow-up | `both` | 14 | 0.714 | 0.857 | 1.000 | 0.814 |
| `tr` | follow-up | `vectors` | 14 | 0.714 | 0.857 | 1.000 | 0.806 |
| `tr` | follow-up | `words` | 14 | 0.286 | 0.286 | 0.357 | 0.304 |

The rows by `vectors` and by `words` of the English questions, and of the Turkish clear and exact ones, are as they were: within one way every ranking weighs the same, so that a first question's one ranking orders as it did, and the constant moved no English follow-up's place that a figure counts. Those of the Turkish follow-ups moved with it: by `vectors` first 0.714 against 0.786, and an MRR of 0.806 against 0.833; by `words` an MRR of 0.304 against 0.298.

### 2026-12-13: the answers were measured, apart from the eval

What no longer holds, under "Consequences", "What it leaves": the answers as a step to come, "stuffing whole documents against retrieving passages, and the instructions' wording". They were measured on this knowledge base and 32 of these questions, with questions of three other kinds beside them, by a probe outside the repository, and what a model is told about its passages was written again from it ([ADR 0058](0058-a-turn-answers-from-the-documents-attached-on-its-branch.md), revision "the paragraph says each case apart"). The sentence under it stands: no answer is asked for by this eval, and nothing in the repository says how a model uses the passages it is shown.
