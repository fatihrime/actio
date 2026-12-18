# 0057. A document's passages are embedded a batch a job, and compared without an index

- **Status:** accepted
- **Date:** 2026-12-10

## Context

Since [ADR 0056](0056-a-document-is-read-in-a-process-of-its-own-and-cut-into-passages.md) the worker reads each uploaded document in a child process and cuts its text into passages, and the document then says `ready`. Nothing embeds the passages. [ADR 0054](0054-texts-are-embedded-by-a-model-the-models-file-names.md) gave Actio the model that turns texts into vectors, `Catalog.embedder`, which nothing called. This record is the step between: each passage embedded, its vector and its words kept in Postgres, and a document that says where that is. No search and no route that gives passages back: the next step searches a conversation's documents, by meaning and by words.

What the choice had to fit:

- **The worker runs one job at a time** ([ADR 0024](0024-background-jobs-in-a-queue-in-postgres.md)): a conversation's title, a document's reading and the queue's upkeep wait for the job in hand. A document's embedding takes minutes: on the development machine, 136 s for one of 1,502 passages, of 1.7 million characters, where a document holds 2 million at the most, and 273 s for one of 9,999 short passages, where it holds 10,000 (under [Measured](#measured)).
- **A job may run more than once,** from its start, after a stop or a worker that died, and with more than one worker twice at once: a handler is safe to repeat and to run beside itself (ADR 0024, revision "the queue looks after what its workers leave behind").
- **The next step compares a question with the passages of one conversation's documents,** a few documents, never every passage of the installation, and finds passages by their words too.
- **A document is in any language,** and Turkish and English are both expected: a word is found whatever the case of its letters, Turkish's dotted and dotless i included.
- **Postgres is the pinned image,** `pgvector/pgvector:0.8.7-pg17`, whose extension is not trusted: creating it takes a superuser, which the stack's role and the tests' role are.
- **`bge-m3` takes 2,048 tokens a text,** and Ollama, told not to cut ([ADR 0054](0054-texts-are-embedded-by-a-model-the-models-file-names.md)), refuses a longer one. How many tokens a character is depends on what it is, and some characters are many (under [Measured](#measured)).
- **What people wrote stays out of the log,** and a model's server may write a passage into the words of its error.
- **One person maintains it, on a budget of nothing:** no new dependency. pgvector's own package for Python needs numpy.

## Options considered

**An index on the vectors:**

1. **HNSW,** pgvector's graph index, `vector_cosine_ops`, with its defaults.
    - Con: every write is slower, and slower as the table grows: a vector took 7 to 10 ms in the first document of 10,000 and 15.5 to 16.7 ms in the fifth, and the index held 391 MB for 50,000 passages, as much as the vectors themselves.
    - Con: under a document's filter it gave 5 rows of the 8 asked, the others' passages taking the rest of its 40 nearest, unless told to scan on, and for a document of 200 passages none, forced through it.
2. **None: every passage of the conversation's documents compared, exactly.** Chosen. Found by the primary key's `document_id`, they cost about 10 ms a thousand: 97.7 ms for a document of 10,000, 1.5 ms for one of 200.

**Where a passage's vector is kept:**

1. **A table of its own,** a row a vector.
    - Con: one more table, a join at every search, and a row to keep in step with its passage, which is deleted with its document either way.
2. **A column of `passages`,** null until the passage is embedded. Chosen: a passage and its vector are written, read and deleted together, and a read of passages that doesn't ask for the vector carries none of its 4 kB.

**How a passage's words are made:**

1. **A language's configuration,** `turkish` or `english`, which stems words and drops the common ones.
    - Con: a document is in any language, and a configuration is one: `turkish` makes `bisikletler` and `bisikletin` `bisiklet` and drops `ve` and `için`, `english` makes `bicycles` `bicycl`, and either does that to the other's words too.
2. **`simple`, which stems nothing and drops nothing,** generated and stored by Postgres, with Turkish's three letters i folded to one first. Chosen.

**How a document's passages are embedded:**

1. **One job for the whole document.**
    - Con: minutes, in which the worker runs nothing else: a conversation's title, another document's reading.
2. **A batch a job:** 64 passages, about 5 s, and the job deferred again while passages are left. Chosen: a job deferred meanwhile is older than the next batch's, and the queue takes the older first.

**What a document says while its passages are embedded:**

1. **`waiting`, as before it was read.**
    - Con: the reading and the embedding are two steps, each with its own job and its own tries: a run of one would have to tell from the passages which step it is at.
2. **`ready`, as soon as it is read.**
    - Con: a search would leave out the passages that have no vector yet, without a word.
3. **A state of its own, `embedding`.** Chosen.

**An installation whose models file names no model that embeds:**

1. **Documents found by their words alone.**
    - Con: a `ready` document would have passages without vectors, a search would be the weaker one without a word, and a model named later would leave the documents kept before it unembedded.
2. **No documents:** an upload is refused, and the list says that none may be kept. Chosen.

## Decision

**The worker embeds a document's passages a batch of 64 a job, with the model the models file names, past no gate, and keeps each passage's vector in a column of `passages`, with no index on it, and its words in a generated column, by `simple`, with a GIN index. A document read and cut is `embedding`, and `ready` once every passage has its vector. What is embedded of a passage is written out as NFKC and cut at 1,600 characters. An installation without a model that embeds keeps no documents.**

**The tables** (migration 0022, written as plain SQL, which imports nothing of the application's):

- **pgvector's extension,** `CREATE EXTENSION IF NOT EXISTS vector`: a role that is no superuser passes it once a superuser has created it, and can't drop it, so going back never drops it;
- **`passages.embedding`,** `vector(1024)`, null until the passage is embedded, with no index;
- **`passages.words`,** a `tsvector` that Postgres generates and stores, never null, `to_tsvector('simple', translate(coalesce(heading, '') || ' ' || text, 'İIı', 'iii'))`, with a GIN index, `ix_passages_words`. The heading's words are the passage's too. The `translate` folds the dotted capital İ, the plain capital I and the dotless ı to `i` before the words are made, so that `ISI`, `ısı`, `Isı` and `isi` are one word whatever the database's locale: its `lower` alone made three of them;
- **`documents.state`** gains `embedding`, and its check is replaced;
- **the documents there are:** one `ready` at 0021 was read and cut and has no vectors: it is made `embedding`, its tries 0, and the job that embeds it is deferred, oldest first, in the queue's own SQL, as migration 0021 defers the job that reads one. `waiting` and `failed` ones are left as they are. Going back deletes the jobs of that name that haven't run, makes `embedding` documents `ready`, what `ready` meant at 0021, drops the index and the two columns, and puts the old check back.

**The type** (`actio.knowledge.models.Vector`), of our own: a SQLAlchemy `UserDefinedType` that writes a vector as pgvector's text, `[0.1,0.2,…]`, which psycopg sends untyped and Postgres takes as a vector, and reads it back as a list of floats, each number as Postgres keeps it, in 4 bytes. It is registered among the names the Postgres dialect reflects, with the length reflection passes it: without that, reflection warned "Did not recognize type 'vector'", and the check that the models and the migrations agree, run with warnings made errors, failed. With it, that check notices a column of another length, and a missing GIN index; it compares no generated expression, so a test holds the database's expression for `words` to the code's (`models.WORDS`). `VECTOR_LENGTH`, 1,024, is the one place the number stands in the code; the migration writes it out. The column is loaded only when asked for (`deferred`), as `words` is.

**What is embedded of a passage** (`embedding.as_embedded`), one function, through which a question is to go too: the heading's path, a blank line and the text, or the text alone, written out as Unicode's form NFKC, `unicodedata.normalize("NFKC", …)`, and cut to 1,600 characters (`EMBEDDED_AT_MOST`). NFKC writes a character that the model's tokenizer would write out as several, a ligature, a vulgar fraction, a number in parentheses, an Arabic presentation form, as the characters it stands for, so that the cut counts what the model reads. A passage of ordinary text, 1,402 characters at the most with its heading, is never cut; one that NFKC makes longer than 1,600 characters is embedded by its first 1,600, while its words hold all of it. No character is written out by NFKC as white space alone, and a passage begins with one that isn't white space: what is embedded of it is never a text the embedder refuses as blank, which a property test holds over any passage the cut can make.

**The job,** `embed-document` (`embedding.EMBED`):

- **deferred where the reading settles a document:** `documents.read`'s last step writes the passages, makes the document `embedding`, its tries 0, and defers the job, in that transaction, never in a savepoint, with the document's id alone. A reading that gives no passage is `failed`, for `no_text`, as before;
- **`tries` is how many times the step a document is at began:** its reading while `waiting`, the embedding of the batch in hand while `embedding`; 0 again when the reading settles it, and after every batch written;
- **a run** (`embedding.embed`, which takes the database's session factory and what embeds, `Catalog.embedder` or a test's stand-in, and no `now`): in a short transaction, the document's row held `FOR NO KEY UPDATE`; gone, or not `embedding`, the run ends well; with three tries already (`embedding.TRIES_AT_MOST`, at most `jobs.RUNS_AGAIN`), it is made `failed`, for `error`, without anything embedded; else its try is counted, and the next 64 passages without a vector are read, by position, their position, heading and text alone. Then, holding no database connection, they are embedded: sixteen a request, one request after another (`Catalog.embedder`). Then the row is held again: gone or no longer `embedding`, nothing is written; else each vector is written to its passage, only where the passage still has none, and with no passage left without a vector the document is `ready`; else, when this run wrote a vector, the tries go back to 0 and the job is deferred again, in this transaction. A run that wrote none defers none, and leaves the tries as they are: another run wrote them, and deferred, and the count is the batch in hand's. The batch is taken by a plain read, never `FOR UPDATE SKIP LOCKED`, by which the jobs that work through rows in batches take theirs: no lock may be held while the model works, and the document's row, held in the last step, puts two runs' writes one after the other;
- **safe to repeat and to run beside itself:** a run cut off is run again from its start and embeds the same batch, and two runs at once write one set of vectors, leave one next job, and make the document `ready` once;
- **a stop** goes out as it came, the document `embedding` with its try counted, and the queue runs the job again;
- **the embedder's errors, by kind** (`actio_llm.errors`):
    - one of `FOR_NOW`, a server away, too busy or failing: a warning that names the document's id and the error's kind, never its text; on the batch's first and second try the job's own `NotEmbeddedError`, without its cause, in words of kinds and ids, which the worker lists the job with, `again=jobs.Again(errors=(NotEmbeddedError,), waits=(30 s, 5 min))` (`EMBEDDED_AGAIN_AFTER`); on the third the document `failed`, for `error`, and the job ends well, so that no fourth run is waited for only to say so;
    - any other `LLMError`, a model missing from its server, one that can't embed, a request refused: `failed`, for `error`, at once, and the job ends well: no other try would end otherwise;
    - vectors of another length than the column's, as from a models file that names another model: the same, the line saying both lengths;
    - no embedder at all, the worker's models file naming none: the same, the line saying so;
    - anything else nobody expected, while the batch is embedded or its vectors are written: `failed`, for `error`, in a transaction of its own, and the error raised on as it was, so that the job fails with its trace; if even that can't be written, the first error goes on all the same. An error of a run's first step, the database away at its first statement, fails the job as it is, as the reading's does;
- **no new reason:** a document that couldn't be embedded is `failed` for `error`, which now covers it;
- **the log:** one `info` line when a document is `ready`, `document ID (KIND): embedded, N passages`, and one warning for each failed try or ending; no line a batch, never a name, a heading or a word of a text. The reading's own line, `read, N passages`, stays;
- **no gate, no budget, nothing that yields to the answers:** one worker embeds one batch at a time, as ADR 0054 decided for the embedder, and an answer written beside a batch is slower;
- **listed in `actio.worker.listed`,** with the catalog's embedder bound in.

**The API:** `DocumentOut.state` can be `embedding`. When the models file names no model that embeds (`catalog.embedder is None`), the upload is refused, 403, "This installation reads no documents: it has no model that embeds them.", right after the plan's 403 and like it, counting no attempt and reading nothing of the body; and `GET /api/documents` says `at_most` 0, so that a page offers no upload by the rule it has for a plan that allows none.

**The files in `config/`:** `config/models.toml` names `[embeddings]`, `bge-m3` on its Ollama, which documents need: `ollama pull bge-m3`, 1.2 GB. Without the model on the server, a document is read, and then `failed`, the worker's log naming the error's kind; without the table, no document is kept. The cloud example names the same model on its Ollama, and the end-to-end stack's file the fake, under `fake-chat`, a name it is started to serve.

**Tests:**

- **the job** (`apps/api/tests/test_embedding_job.py`), against a stand-in for the embedder, whose vectors are the fake model's for what it was given: what is embedded of a passage, under a heading and without, written out as NFKC, cut at 1,600, an ordinary passage never cut, and a property, with Hypothesis, over any passage the cut can make, never blank and never past the bound; a run that makes a document `ready`; 150 passages in three runs of 64, 64 and 22, by position, each run deferring the next once and putting the tries back to 0; a batch taken by position where the passages were written last first; the next run deferred in the transaction that writes the vectors, which a queue that refuses the job rolls back; a passage with its vector not embedded again; a document gone, `ready`, `failed` or `waiting` embedded by nobody; a vector written while the model worked not written over; two runs at once, of a batch with passages after it and of the last one, one of them ending after the next batch's run began, whose count of tries it leaves, two whose last steps meet, the second waiting for the document's row and deferring none, and one that fails after the other made the document `ready`, which stays so; a stop, and the run after it, which embeds the same batch; no connection held while the batch is embedded; a document deleted, failed or made `ready` between a run's steps; the tries used up by runs cut off, held to `RUNS_AGAIN`; each kind of the embedder's failure, three of `FOR_NOW` tried again twice and failed at the third, four others failed at once, vectors of 512 numbers, no embedder, an error nobody expected, an error writing the vectors, and one whose failure can't be written either; the log's lines without a heading, a word or an error's text; and through the queue, a job deferred while a batch is embedded run before the next batch, and a batch not embedded for now put back after 30 s, then 5 minutes, and failed at its third try;
- **the states** (`test_documents.py`): the database's check and the model's own, which Alembic doesn't compare, each naming the code's four;
- **the reading** (`test_reading_job.py`): a document read is `embedding`, its tries 0, the job that embeds it deferred with its id alone, in the reading's own transaction, which a queue that refuses that job rolls back; a reading that gives no passage is `failed`, for `no_text`;
- **the vector and the words** (`test_passages.py`): a vector written and read back equal, one of another length refused, no vector until a passage is embedded, a passage read whole carrying neither its vector nor its words, the table reflected with its type and no warning, the database's expression for the words the code's, `ISI`, `ısı`, `Isı` and `isi` one word and `İstanbul` found by `istanbul`, a heading's words found and none stemmed, the GIN index there and no index on the vectors;
- **the migration** (`test_schema.py`): from a database at 0021 with a `ready` document and its passages, a `waiting` one and a `failed` one, the first `embedding` with its tries 0 and its job deferred as the queue's own code defers one, the others untouched; going back, the jobs that haven't run deleted, the document `ready`, the columns and the index gone, the extension kept, the old check back; forward again, and a worker of the test makes the document `ready` with every vector. The documents of migration 0021 are read and embedded by a worker of the test too;
- **the API** (`test_documents_api.py`): an upload read and embedded through the queue with the real `Catalog.embedder` on the fake model, `ready`, each passage's vector the fake's for what is embedded of it, and the passage nearest a question's vector, by `<=>`, the one that shares its words; on an app whose models name no model that embeds, the upload refused 403 in its own words, after the plan's, counting no attempt and reading no body, and the list's `at_most` 0; the description;
- **the worker's list** (`test_worker.py`), the shipped models files (`test_catalog.py`) and the end-to-end stack's fake, which serves the name the file asks it to embed under (`deploy/tests/test_compose_policy.py`);
- **the whole stack** (`apps/web/e2e/documents.spec.ts`): the PDF written by hand `ready`, read and then embedded by the stack's worker on the fake model.

## Consequences

- **Easier:**
    - the next step compares a question's vector with a conversation's passages in SQL, `embedding <=> :question`, exactly, and finds them by their words through the GIN index;
    - a title or another document's reading waits behind one batch of a document being embedded, where it would have waited minutes: on the development machine's stack a title asked for beside a document of 9,999 passages was written 3.6 s after its answer's end, and 0.2 to 0.4 s after it with nothing else going on;
    - a document says when it is ready to be answered from, and its passages are never half there for a search.
- **Harder:**
    - a passage's vector is 4 kB of numbers, and took 5.3 kB on disk on the stack, kept apart from its row: a document of 1,502 passages took 14 MB in all there, 9 kB a passage, with its rows, its words' index and the primary key's, and one of 9,999 short passages 66 MB;
    - a document of 10,000 passages is embedded in 157 jobs, each with two or three of the queue's lines in the log;
    - the migration needs a superuser where the extension isn't there yet.
- **What it leaves:**
    - **a search compares every passage of a conversation's documents:** about 10 ms a thousand passages here, 453 ms for 50,000; a conversation of many large documents is slower to answer from, and an index would be the answer then, with its iterative scan under a filter;
    - **an answer written beside a batch is slower,** as ADR 0054 found: no gate, no budget and nothing that yields to the answers;
    - **a passage that NFKC makes longer than 1,600 characters is embedded by its first 1,600,** and a heading that NFKC writes out past 1,600, as one of 200 characters that each write out as 18, leaves nothing of its text embedded; its words hold all of it;
    - **`simple` stems nothing:** `chain` doesn't find `chains`, and a language's common words are words too;
    - **a model of another length** fails every document's embedding until a migration changes the column; the vectors of a model replaced by another of the same length are kept, and compared with the new model's;
    - **an installation whose models file no longer names a model that embeds** keeps its documents, refuses new ones, and fails those whose embedding was under way;
    - **a document's embedding waits behind every job deferred before its next batch,** and the jobs of two documents take turns, a batch each;
    - **a document can stay `embedding`:** one whose job failed at its run's first statement, the database away, or whose failure couldn't be written, has no job left, and nothing looks for documents left so, as nothing looks for those left `waiting` (ADR 0056): its owner deletes it;
    - **a model that answers a number a float's 4 bytes can't hold,** as `1e39`, fails the document as any error of the writing does, the job with it, where vectors of another length fail the document alone;
    - **a cloud provider's embedding route was never asked:** the cloud example names the local model.
- **How to reverse it:** migration 0022 down, which deletes the jobs that haven't run, makes `embedding` documents `ready`, and drops the index and the two columns, leaving the extension; `actio.knowledge.embedding`, its deferral in `documents._settled` and its job in `actio.worker.listed`; `Vector`, `VECTOR_LENGTH`, `WORDS`, `embedding` and `words` in `actio.knowledge.models`, and `embedding` in `State`; the 403 and `at_most` 0 in `actio.api.documents`, and `make openapi`; `[embeddings]` in the three models files; the tests above; and the rules in `conventions/api/documents.md`, with their opening words in `apps/api/AGENTS.md`.

## Measured

The supervisor's, on 2026-12-10, on the development machine, a MacBook Pro M1 Pro, the machine's load 5 to 7.

**pgvector in the pinned image** (`pgvector/pgvector:0.8.7-pg17`, Postgres 17.11): the extension's version 0.8.7, not trusted; a role that is no superuser: `permission denied to create extension "vector"`; the same role passed `CREATE EXTENSION IF NOT EXISTS vector` once a superuser had created it, used the type, and was refused the drop (`must be owner of extension vector`). A vector of another length than its column's is refused (`expected 4 dimensions, not 3`), and so is `NaN` or an infinity in one.

**An HNSW index, at each write.** A table as `passages` is with this step, the GIN index and an HNSW index (`vector_cosine_ops`, pgvector's defaults) in place before any row; 50,000 passages of about 1,050 characters, five documents of 10,000; then their vectors, random unit vectors of 1,024 numbers, written 64 a statement. A stretch of 2,048 vectors took 14.7 to 20.7 s in the first document, 7 to 10 ms a vector, and 31.7 to 34.1 s in the fifth, 15.5 to 16.7 ms a vector; the slowest statement of 64 took 0.81 s at the start and 1.52 s near the end. Random vectors are the hardest case for such a graph: real ones may cost less. Afterwards the index held 391 MB, 7.8 kB a passage; the vectors themselves, kept apart from their rows, 391 MB; the rows 112 MB; the GIN index 61 MB; the primary key's 2.2 MB: 962 MB in all, and 571 MB without the HNSW index.

**The eight nearest passages, with that index and without,** among the 50,000 and a sixth document of 200, the question a vector near one passage:

| Which passages | Through the HNSW index | Every passage compared |
|---|---|---|
| One document of 10,000 | 5 rows of the 8 asked for, 7.7 ms: the index gave its 40 nearest, and 35 were other documents' | 8 rows, 97.7 ms |
| The same, with `hnsw.iterative_scan = strict_order`, the plan forced | 8 rows, the index's own scan 18.7 ms | |
| The document of 200 | the planner chose the primary key by itself; forced through the index, 0 rows, and with the iterative scan 8 rows, the index's own scan 94 ms | 8 rows, 1.5 ms |
| Three documents, 30,000 | 8 rows, 3.4 ms | 8 rows, 312 ms |
| All 50,200 | 8 rows, 8.0 ms, two of them among the true eight | 8 rows, 453 ms |

So comparing every passage costs about 10 ms a thousand, and is exact; the index is fast over everything, and under a document's filter gives fewer rows than asked unless told to scan on.

**By words,** the same table: any of five words within one document of 10,000, ranked, 5.8 ms (380 passages matched); a word every passage of the document has, 51 to 57 ms (10,000 ranked).

**Turkish letters in the image's database** (`en_US.utf8`): `lower` makes `İ` and `I` both `i` and leaves `ı`, so `to_tsvector('simple', …)` made `ISI`, `ısı` and `Isı` three words, `isi`, `ısı`, `isı`; with the `translate` before it, one. `simple` leaves `bisikletler` and `bisikletin` as they are; `turkish` makes both `bisiklet` and drops `ve` and `için`; `english` makes `bicycles` `bicycl`.

**`bge-m3`'s tokens** (Ollama 0.40.16, `/api/embed`, told not to cut) for 1,402 characters: English 390, Turkish 324; emoji 1,404; punctuation 1,404; private-use characters 1,405; Chinese 1,288; hex 1,015; squared katakana words 1,873; roman numerals 1,754; refused, as over the model's 2,048: ligatures, vulgar fractions, parenthesized numbers, Arabic presentation forms, U+FDFA (which NFKC writes out as 18 characters) and U+FDFB. The same kinds written out by NFKC and cut at 1,600 characters: none refused, 1,603 at the most (private-use characters, flags), and 24 texts of random characters, half of them with a space between every two, 1,393 at the most.

**`bge-m3`'s speed** for passages of 1,200 characters under a heading, about 316 tokens each, sixteen a request, one request after another: a request 1.21 to 1.32 s; 64 passages 4.87 to 5.02 s; 128 passages 9.77 to 9.91 s: 12.2 to 13.1 passages a second. One passage alone 96 ms, a question of 16 tokens 48 ms.

**The type, tried in a scratch copy** (SQLAlchemy 2.1, psycopg 3.3, Alembic 1.20):

- writing and reading need no cast: psycopg sends the text untyped and Postgres takes it as a vector, in an `INSERT`, an executemany `UPDATE` and as the right side of `<=>`;
- the tests turn warnings into errors, and reflection warned "Did not recognize type 'vector'", which failed `test_the_models_and_the_migrations_agree`: with the type registered among the Postgres dialect's reflected names, with a constructor that takes the length reflection passes it, `schema.check` passed, and it noticed a migration that said `vector(512)` and one without the GIN index;
- Alembic does not notice a different generated expression: a migration without the `translate` passed the check;
- an executemany `UPDATE` of the mapped class with a `WHERE` beyond the primary key is refused by the ORM ("bulk synchronize of persistent objects not supported"): the table, or `synchronize_session=None`, is taken;
- a distance, `embedding <=> :q`, takes the left side's type unless told (`.op("<=>", return_type=Float())`).

**A brute force over every code point,** by the coder, and run again by the supervisor, in Python 3.13.18's `unicodedata` (Unicode 15.1): none that isn't white space is written out by NFKC as white space alone, or as nothing; fifty begin with a space when written out, as the diaeresis U+00A8 does, each with a mark after it; the longest, U+FDFA, is written out as 18 characters.

**A number outside a float's 4 bytes,** in the pinned image: `'[1e39]'::vector(1)` and `'[3.5e38]'` were refused (`"1e39" is out of range for type vector`); `1e38` was taken, and `1e-46` kept as 0.

**On the stack itself** (`make up`, built from this step's tree; `bge-m3` on Ollama 0.40.16 on the same machine, the machine's load 5 to 6). Times are from an upload's start to the first read of the document that said so, asked every 0.1 s:

- **The documents read before:** two uploaded while the stack still ran the last step's code, `ready` there with 17 and 39 passages, were `embedding` after the migration, and embedded by the jobs it deferred, the older first, in 3.05 s, the model's load with it, and 2.93 s: `ready`, every passage with a vector of 1,024 numbers. A third, `failed` there for `locked`, was left as it was.
- **The largest documents:** a PDF of 501 pages, 1.7 million characters, 1,502 passages: read after 2.5 s, `ready` after 138.5 s, 24 runs, 11 passages a second with everything between. A Markdown file of 1.9 million characters, 2,000 passages: `ready` after 127.3 s. A Markdown file of 9,999 headings with a line each, 9,999 passages of about 100 characters: read after 1.5 s, `ready` after 274.5 s, 157 runs, 1.7 s a run on average. Each vector of the first two documents was of length 1.0000.
- **Small ones:** three passages after 0.56 s; a Word file of 8 after 1.0 s; a PDF of 5 pages, 17 passages, after 1.9 s; a paper of 15 pages, 39 passages, after 3.4 s; one under a password and a scan `failed` as before, for `locked` and `no_text`, after 0.44 s and 0.46 s.
- **Characters written out as several:** a text of eight passages, six of them 1,150 characters of ligatures, of vulgar fractions, of parenthesized numbers, of Arabic presentation forms and of U+FDFA, with and without spaces: `ready` after 1.7 s, each of the eight with its vector; a question in Turkish was nearest the one passage that answers it, at a distance of 0.313, the next at 0.637.
- **Turkish's letters:** of three passages under the headings `IŞIK VE ISI`, `İSTANBUL SERVİSİ` and `Zincir`, a search for any of a question's words, `ISI` among them, found all three, each under the heading that holds it, and the question's vector was nearest the passage that answers it, 0.233, the next 0.507.
- **A title beside a document being embedded:** with nothing else going on, a conversation's title was in the list 0.35 s and 0.24 s after its answer's end; asked for while the 9,999 passages were embedded, 3.60 s after it. The worker's log has the title's job between two of the document's runs: it began 7 ms after the run in hand ended, a run of 3.8 s, and the document's next run began after it. Read in Procrastinate 3.11.0's own SQL (`schema.sql`): a worker takes the job of the highest priority, and among those the lowest id, `ORDER BY jobs.priority DESC, jobs.id ASC`, and every job here has priority 0.
- **On disk,** by the table's own sizes with one document in it: the 1,502 passages took 14 MB in all, their vectors 8,016 kB, 5.3 kB each, their rows 4,000 kB, the words' index 1,600 kB and the primary key's 136 kB; the 9,999 short ones 66 MB, their vectors 52 MB, 5.3 kB each, read a second after the document was deleted, before the table gave any page back. The probe above, which wrote its vectors by another statement, had 7.8 kB a vector.
- **The worker's container** (256 MiB): 102 MB after the 1,502 passages and 125 MB at its most until then; 118 MB and 134 MB after the 9,999.
- **A batch's time moves with what else the machine does:** the same PDF of 152 passages, three runs, uploaded three times an hour later on the build of the final tree, the machine's load 5 to 9 and the system's own scan running at first: `ready` after 26.5 s, 24.2 s and 19.5 s, its runs of 64 taking 6.1 to 14.7 s, where `bge-m3` asked alone took 5.4 s for 64 passages right after.
- **Two documents at once,** of three batches each, uploaded 20 ms apart: the worker read the first, read the second, and then embedded a batch of each in turn, three times; they were `ready` after 26.1 s and 28.0 s.
- **A model the server hasn't got** (a models file of the look's own, naming one): a document was read, and `failed`, for `error`, 0.46 s after its upload; the worker's line, `not embedded (error), its model failed (ModelNotFoundError)`.
- **A server that is away** (a models file of the look's own, whose model that embeds is at an address where nothing listens): the job's runs began 0.3 s after the upload, 30.05 s after the first, and 5 min 1.7 s after the second, the first two each saying `not embedded for now (ConnectionFailedError), and its job is run again`, and the queue `Error, to retry`; the third made the document `failed`, for `error`, 332 s after its upload, and the job ended well.
- **No model named** (a models file of the look's own, without the table): the list said `at_most` 0, and the upload was refused, 403, "This installation reads no documents: it has no model that embeds them."

## Revisions

### 2026-12-10: the search it prepared is built

A turn searches the passages of the documents attached on its branch now ([ADR 0058](0058-a-turn-answers-from-the-documents-attached-on-its-branch.md)), as "Easier" foresaw: every passage of those documents compared with the question's vector by `<=>`, exactly, without an index, and found by any of the question's words, ranked by `ts_rank`: for an ordinary question, whose common words nearly every passage holds, Postgres read the named documents' passages by the primary key and filtered them, and went through the GIN index too for rare words alone (ADR 0058, "Measured"); the two rankings fused by reciprocal rank fusion, and the first six shown to the turn's model. One answer is searched among 20,000 passages at the most, counted where a question brings a document: about 0.4 s for an ordinary question at that bound on the development machine. What is embedded of a question is `as_embedded` of its words, as the decision said, their white space at either end taken away first. "No search", in the context, no longer holds; no route gives passages back still. The rest of this record stands.

### 2026-12-11: a document left `embedding` is cleared away after an hour

Of "a document can stay `embedding` … nothing looks for documents left so, as nothing looks for those left `waiting` (ADR 0056): its owner deletes it", under "What it leaves", the end no longer holds ([ADR 0060](0060-a-document-goes-with-the-last-conversation-that-holds-it.md)): no question can bring a document that isn't `ready`, so the job of the worker's that clears away the documents no question brought deletes one left `embedding` too, once an hour has passed since its upload. Nothing embeds it again. The rest of this record stands.

### 2026-12-18: the knowledge base's documents are searched by a channel's turn, and never cleared away

Two things above hold of an account's documents alone ([ADR 0080](0080-an-installations-knowledge-base-is-documents-of-no-account-which-a-channels-chats-are-answered-from.md)). A document of no account, one of the installation's knowledge base, left `embedding` stays until the next load replaces it, or `actio knowledge --none` empties the knowledge base: the worker's job never clears it away. And "one answer is searched among 20,000 passages at the most", in the revision "the search it prepared is built", is a conversation's bound: a channel's turn searches the knowledge base's `ready` documents beside its branch's, every passage of them compared as above, and nothing bounds them but the knowledge base's 100 files of 10 MB. `actio knowledge` says when they are past 20,000. The rest of this record stands.
