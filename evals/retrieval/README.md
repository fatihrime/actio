# The retrieval eval

The eval scores how often Actio's search of documents finds the section that answers a question. It runs the product's own code, the reader that cuts a document into passages, what is embedded of a passage and of a question, and the search, on a knowledge base of the repository's own, the help pages of Velora Cycles in English and in Turkish, with questions whose answering section is known. The one thing replaced is the model that embeds texts: its vectors are recorded in the repository, so that the figures are held in CI without the model. Why it is made so is in [ADR 0065](https://fatihrime.github.io/actio/adr/0065-the-search-is-scored-on-a-knowledge-base-of-the-repositorys-own/).

## What it measures, and what it doesn't

- **Whether the right section is found:** each question is searched among the passages of all the knowledge base's documents together, both languages', as a turn's route searches its documents, and each way is cut to the six passages a model is shown. A passage is right when it is under the question's section, in either language: the section's heading path, in its document.
- **Three ways:**
    - **`both`**, the product's search: the question's rankings by vectors and by words, fused, and for a follow-up the second text's two rankings as well ([ADR 0058](https://fatihrime.github.io/actio/adr/0058-a-turn-answers-from-the-documents-attached-on-its-branch/));
    - **`vectors`**, the same rankings by vectors alone, fused;
    - **`words`**, the same rankings by words alone, fused.
- **The figures,** for each language, each kind of question and all kinds together, and each way: a question's rank is the place, from 1, of the first right passage among the six, or none; **recall@k** is the share of questions ranked k or better, for k = 1, 3 and 6; **MRR** is the mean of 1 / rank, 0 for a question with none.
- **What it doesn't measure:**
    - **answers:** no model is asked, and nothing says whether a model answers well from the passages it is shown, nor how it uses them;
    - **questions that aren't about the knowledge base:** every question has a section that answers it;
    - **a large knowledge base:** some 245 passages, where the product searches up to 20,000 for one answer. A knowledge base of this size is easier than a large one;
    - **other kinds of file:** Markdown alone, read as a text with headings, and no PDF or Word file;
    - **another embedding model:** one, `bge-m3`, the shipped models file's;
    - **questions written by someone else:** the questions were written by the same hand as the knowledge base.
- **What it leaves to later steps, which stand on it:** a comparison of embedding models; the search's settings, the words' ranking, the weights of a follow-up's rankings, and a floor for questions that aren't about the documents; and the answers, stuffing whole documents against retrieving passages, and the wording of the instructions.

## How to run it

It needs Docker, for a throwaway Postgres it starts and removes, or a Postgres server named with `--postgres`. Recording the vectors again needs the models file's model that embeds as well, `bge-m3` on Ollama for the shipped file.

```sh
make eval-retrieval
make eval-retrieval args=--misses
make eval-retrieval args="--record --note 'Apple M1 Pro, 16 GB, Ollama 0.40.16'"
make eval-retrieval args=--table
make eval-retrieval args=--help
```

`make eval-retrieval` runs `uv run python -m evals.retrieval`, from the repository's root. A run reads the knowledge base and the questions, looks up the recorded vector of every text it embeds, writes every document into a database of its own, searches every question three ways, prints its model's section of the table, writes the results file and `RESULTS.md`, and holds the product's search to its floors. From recorded vectors, a whole run took about 6 s on the development machine, the throwaway container's start included. What its arguments do:

- **`--record`:** embed every text the run embeds again, with the models file's model that embeds, through the product's own client (`Catalog.embedder`), and write the model's store of vectors anew, holding those texts and no others; then score from it. The address of Ollama is the API's, `ACTIO_OLLAMA_URL`, or else `http://127.0.0.1:11434`.
- **`--note TEXT`,** with `--record`: what the machine is, in your words, kept with the vectors and said in the results.
- **`--models-file PATH`:** the models file, whose `[embeddings]` table names the model whose vectors are scored. Without it, the one `ACTIO_MODELS_FILE` names, from the shell, or else `config/models.toml`, as `make preflight` finds it, with the API's own reader. `make eval-retrieval` doesn't read `.env`.
- **`--postgres URL`:** a Postgres server with pgvector, as a role that may create databases, in the place of the throwaway container. The run makes a database of its own on it, migrated as the API's is, and drops it at the end.
- **`--results DIR`:** the folder of the results files, with `RESULTS.md` beside it, in the place of `evals/retrieval/results/`.
- **`--table`:** write `RESULTS.md` from the results files, and run nothing: no models file, knowledge base or database is read.
- **`--misses`:** after the table, print each question whose section the product's search didn't show: its id, language and kind, its words, the questions before it, its sections, and the document and heading of each passage shown, in order.

A run ends with status 0 when it went to its end and the floors held, and with status 1, in one line, when the models file can't be read or has no `[embeddings]` table, a text has no recorded vector, or the recorded ones are of another length than a passage keeps, the model that embeds can't be reached, or answers another number of vectors than texts or vectors of another length, there is neither Docker nor `--postgres`, a results file isn't one a run wrote, or the product's search is below a floor, said with which figure and by how much, or no question of a language that has floors was searched. Arguments it can't read end it with status 2.

Without `--postgres`, the throwaway container is of the Postgres image `compose.yaml` pins, published on 127.0.0.1 alone, its data in memory and its password the run's own, and it is waited for 30 s at the most. It is removed at the end, whatever happened: Ctrl-C, a closed terminal and `kill` end a run alike, with 128 and the signal's number for its status, once the container is gone. A signal that was ignored when the run began stays ignored, as under `nohup`.

**It is not part of `make check`,** which runs its tests instead (below).

## The knowledge base

`kb/velora/` is the help pages of Velora Cycles, a fictional maker of bicycles with three shops and a web shop, written from scratch for the eval and for the support bot that will answer from the same files. Each document says, in a line under its title, that the company is fictional and that everything in it is made up.

- **Five documents a language,** in `en/` and `tr/`, the Turkish one the twin of the English one: the same sections in the same order, with the same facts and figures, written as each language writes them. A twin has the same number at the start of its file's name:
    1. the models, eight bicycles, each a section with the same four under it, the frame and sizes, the gears and brakes, the weight and load, and the price and colours, so that each is a near twin of the other models' same section;
    2. warranty and returns;
    3. service and maintenance, with the workshop's packages by their codes;
    4. orders and delivery, with the three shops;
    5. e-bikes, with the display's error codes, each code or pair of codes a section, and the part numbers of batteries and chargers.
- **Markdown with ATX headings,** read as the product reads an upload of a Markdown file: its kind told by its bytes, which must be a text, and its passages as the product's reader cuts them, each under the path of the headings above it, joined by ` > `. Most sections are one passage; a few are longer on purpose, so that the cut is exercised.
- **One place for each fact:** no two sections answer the same question, in either language.

**To add a document,** write it in both languages, each as `<number>-<name>.md` in its language's folder, the same number for the twins, with the line under the title that says it is fictional; then record the vectors again, and add questions about it. Use fictional names and data alone: no real company, brand or product, no phone number, and email addresses at `velora.example`.

## The questions

`questions.toml` holds 60 entries, each one question asked in English and in Turkish, so 120 questions:

- **36 clear:** a question that names what it asks about, worded as a customer would ask it, not in the section's own words where the language allows; a third of them about the models, among the near twins;
- **10 exact:** a question whose only handle is a code as the knowledge base writes it, an error code, a part number or a service package's code;
- **14 follow-up:** a question that doesn't name its subject, with the questions before it in its conversation: six with one before, which names the subject; four with two before, the first about another subject and the second naming this one; and four with two before, the first naming the subject and the second a follow-up itself.

An entry:

```toml
[[question]]
id = "kalder-gears-after-its-price"
kind = "follow-up"
en.before = ["How much does the Kalder cost?"]
en.asked = "And what gears does it come with?"
en.document = "en/1-models.md"
en.heading = "Velora Cycles: the models > Kalder, the gravel bike > Gears and brakes"
tr.before = ["Kalder'in fiyatı ne kadar?"]
tr.asked = "Peki hangi viteslerle geliyor?"
tr.document = "tr/1-modeller.md"
tr.heading = "Velora Cycles: modeller > Kalder, gravel bisikleti > Vites ve frenler"
```

`before` is for a follow-up alone, oldest first, as a conversation reads; a follow-up is searched as a turn's route searches it, with its own words and with a second text of its words and those of the questions before it, newest first, three at the most. `document` and `heading` name the section that answers it, exactly as its passages have it: `make eval-retrieval args=--misses` prints the headings of what was shown, and a heading no passage of the document has is refused in one line.

**To add a question,** add an entry in both languages, check that no other section answers it, and record the vectors again: a new question is a new text to embed.

## The vectors

The vectors of every text a run embeds are in `vectors/<model>/`, by the model's name on its server: what is embedded of each passage, each question, and each follow-up's second text.

- **Each vector** is kept as its text's SHA-256 digest, then its 1,024 numbers as little-endian float32, what Postgres keeps of a passage's vector, in files named by the digests' first hexadecimal digits, as few digits as keep every file under 400 kB, the records sorted by digest. So the same texts write the same bytes, whatever order they were asked in.
- **`index.json`** says the model, its provider, the vectors' length, the day they were recorded and the run's note.
- **Record them again** after any change to the knowledge base, the questions, the product's reader or cut, what is embedded of a text, or the models file's model that embeds: a run that finds a text without a vector says how many, names the first, and stops, so that nothing is scored from vectors of another text. Then commit the store, the results file and `RESULTS.md` together.

## What CI holds

`make check` runs the eval's tests, `evals/retrieval/tests/`, which need Docker as the API's tests do, and no model: they score one run of the committed knowledge base, questions and vectors, shared by every test that needs it, and hold

- **the floors:** the product's search, for each language over all its kinds of question, keeps its recall@6 and its MRR at the floors in `evals/retrieval/scoring.py` (`FLOORS`); a run below one ends with status 1, and so does one that searched no question of a language that has floors;
- **the committed results:** a fresh score differs from `results/<model>.json` by one question at the most in any figure of any row, since a distance is a sum of floats that another processor may make otherwise in its last bit;
- **the table:** `RESULTS.md` is the table of the committed results files, byte for byte;
- **the store:** it holds exactly the texts a run embeds, each with 1,024 numbers; the same texts in another order write the same bytes, a vector read back is the float32 written, and no file is over the bound; a text without a vector ends the run with the line that says to record;
- **the knowledge base and the questions:** every document read as a Markdown text with headings, twins with the same sections, each saying it is fictional; the questions' kinds counted, their ids unique, each asked in both languages, a follow-up alone with questions before it, and each section one a passage of its language is under;
- **the mechanics,** on a small knowledge base of the test's own with the fake model's vectors, made of a text's words alone: what each way finds, a follow-up found by the question before it, a wrong section scoring nothing, and the documents' ids the same in a second run;
- **the texts a question is searched with,** alone and as a follow-up, the same as a turn's route makes them;
- **the scoring's arithmetic, the command line,** a recording through the fake model, and the runner's throwaway Postgres, which answers with pgvector and is gone afterwards, also when a signal stopped the run while it was up;
- **how a run is stopped:** the first signal raised where the run is, one that comes during an ending kept until the ending is over, and one that was ignored left ignored;
- **the run's own database:** a drop that fails never said in the place of what ended the run, and an address that can't be read said without its password.

## Where the results are

A run writes the model's results file, `results/<model>.json`: the model, when its vectors were recorded and the note, the knowledge base's documents and passages by language, the questions by kind, and the rows, with keys sorted, so that a run that changed nothing writes the same bytes. `RESULTS.md`, beside the results folder, is written from every results file after each run, and by `--table`.
