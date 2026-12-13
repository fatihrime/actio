# 0066. The model that embeds stays `bge-m3`, after a comparison on the retrieval eval

- **Status:** accepted
- **Date:** 2026-12-12

## Context

Actio finds the passages of a document that answer a question by the vectors one model makes of each passage and of the question ([ADR 0054](0054-texts-are-embedded-by-a-model-the-models-file-names.md), [ADR 0057](0057-a-documents-passages-are-embedded-a-batch-a-job-and-compared-without-an-index.md), [ADR 0058](0058-a-turn-answers-from-the-documents-attached-on-its-branch.md)). The shipped models file names `bge-m3` for it, on Ollama. ADR 0054 took it as "the model the phase was planned with": it gives 1,024 numbers for a text, it is made for many languages, and Ollama serves it with the MIT license. One Turkish question was tried against one English passage. It was never compared with another model.

Since [ADR 0065](0065-the-search-is-scored-on-a-knowledge-base-of-the-repositorys-own.md) the repository scores its search on a knowledge base of its own, in English and Turkish, with 60 questions asked in both languages. Since that record's revision "the eval scores other models that embed", the eval scores another model as a run of `evals/retrieval/compared.toml`, with what the model's maker says to send before a question and before a passage (a prefix). ADR 0065 left the comparison to a step of its own. This is its record.

What the choice had to fit, read on 2026-12-12:

- **What the product can use as built:**
    - a model whose vectors are 1,024 numbers: a passage's column is `vector(1024)`, and a model of another length fails every document's embedding (ADR 0057, "What it leaves");
    - sent each text as it is: the models file's `[embeddings]` table has `provider` and `model` alone, and the embedder sends no prefix (ADR 0054, "What it leaves");
    - a text of up to 1,600 characters, which Ollama is told not to cut: a model whose window is shorter than a text refuses it, and the document fails.
- **It runs beside the chat model,** on the machine of whoever installs Actio: there the shipped chat model took 3.4 GB of memory and `bge-m3` 689 MB (ADR 0054, "Measured").
- **Ollama's library listed 14 embedding models.** Eight say, in the library's list or on their own page, that they are made for many languages. These six were compared, each under 1.5 GB to download:

    | Model, as pulled | Download | Parameters | Numbers | Window | Its weights | License | Its maker says to send |
    |---|---|---|---|---|---|---|---|
    | `bge-m3` | 1.2 GB | 567 million | 1,024 | 8,192 | 16 bits | MIT | nothing |
    | `snowflake-arctic-embed2` | 1.2 GB | 567 million | 1,024 | 8,192 | 16 bits | Apache-2.0 | `query: ` before a question |
    | `qwen3-embedding:0.6b` | 639 MB | 596 million | 1,024 | 32,768 | 8 bits | Apache-2.0 | an instruction in English and `Query:` before a question |
    | `embeddinggemma` | 621 MB | 308 million | 768 | 2,048 | 16 bits | Gemma Terms of Use | `task: search result \| query: ` before a question, `title: none \| text: ` before a passage |
    | `embeddinggemma-2:270m` | 378 MB | 271 million | 768 | 8,192 | 4 bits | Apache-2.0 | the same two |
    | `nomic-embed-text-v2-moe` | 957 MB | 475 million | 768 | 512 | 16 bits | Apache-2.0 | `search_query: ` before a question, `search_document: ` before a passage |

    The download, the parameters and the weights are what `ollama list` and `ollama show` said of each on the development machine, a Mac with Apple silicon; the numbers are those of the vectors recorded; the window, the license and the prefix are each maker's model card's. For `embeddinggemma-2`'s window `ollama show` says 262,144, and its card 8,192. Its card says to run it in `bfloat16` or `float32`, never in `float16`, and that its own figures are of "the full-precision checkpoint"; the tag `270m` is a build of 4 bits there, so its `bfloat16` build, `270m-bf16-text`, 574 MB, was pulled as well.

- **Left out:**
    - `qwen3-embedding` at `4b` and `8b`, 2.5 and 4.7 GB to download, for their size beside a chat model on a laptop;
    - the other two of the eight: `granite-embedding:278m`, whose card names twelve languages, Turkish not among them, and `paraphrase-multilingual`, whose card reads 128 tokens of a text: 87 of the knowledge base's 245 passages are longer, by `bge-m3`'s count;
    - the six others, none of which the library's list describes as made for many languages;
    - every cloud provider's model: both shipped models files embed on Ollama, and a cloud provider's embedding route was never asked (ADR 0054, "What it leaves").

## Options considered

**What a model is judged by:**

1. **The product's search,** `both`, the rankings by vectors and by words fused.
    - Con: as built, the words' ranking moves that figure more than the model does (ADR 0065, "Measured"): over the thirteen runs the section was first for 0.633 to 0.733 of the English questions, and the highest is the run whose vectors alone are the worst. The step after this one decides what becomes of the words' ranking.
2. **The rankings by vectors alone,** `vectors`: how often the section is first, and how often it is among the six a model is shown, over all kinds of question, in each language. Chosen.

**Which model the shipped models file names:**

1. **Whichever run has the best figure.**
    - Con: no run is ahead of `bge-m3` by more than one question of sixty at the first place in both languages. The two that are level with it need what the product doesn't do: `snowflake-arctic-embed2` its prefix, and `embeddinggemma` its prefixes and a vector of 768 numbers.
2. **`snowflake-arctic-embed2`, as the product would use it today,** with no prefix.
    - Con: level in English, and two questions behind in Turkish at the first place.
3. **`bge-m3`, as shipped.** Chosen.

**A prefix in the product:** two keys of `[embeddings]`, and at the embedder's call whether a text is a question or a passage.

1. **Built now.**
    - Con: the shipped model wants none, so nothing changes for it. It changes the catalog, the turn's route, the job that embeds and their tests, for models the comparison found no better.
2. **Not built, and its price said.** Chosen: what each model loses without its prefix is under "Measured".

**The vectors' length in the product:**

1. **A shorter vector padded with zeros in the product too,** as the eval pads it.
    - Con: no model of 768 numbers is better than the shipped one, and a column that holds the vectors of two models of different lengths compares what can't be compared, where today it refuses.
2. **1,024 numbers, as built.** Chosen.

## Decision

**The shipped models file keeps `bge-m3`. The product sends no prefix and keeps 1,024 numbers for a passage, as built.**

- **Why it stays:** by its vectors alone it puts the section first for 54 of 60 English questions and 55 of 60 Turkish ones, and has it among the six for 59 and all 60. Of the twelve runs compared, none is ahead by more than one question at the first place in both languages. `snowflake-arctic-embed2` with its prefix is one question ahead in English and one behind in Turkish; `embeddinggemma` with its prefixes is level in English and one ahead in Turkish, and one behind among the six there. Each of the two is behind without what it wants: by two Turkish questions and by four.
- **Among the models the product can use as built,** 1,024 numbers and no prefix, `bge-m3` is level or ahead at the first place in both languages. `snowflake-arctic-embed2` has the section among the six for one English question more, and for one Turkish question fewer.
- **What would change it:** a run of `compared.toml` that is ahead of the shipped model by more than one question at the first place in both languages, and behind in neither among the six. If that run sends a prefix or gives another length, the product learns it first.
- **The runs are kept:** `compared.toml` and each run's results file are in the repository, and `evals/retrieval/RESULTS.md` has them side by side.

## Consequences

- **Easier:**
    - why `bge-m3` is a row of a table, and another model is one more entry of `compared.toml` and one command;
    - someone who names another model in their own models file can read what it costs there: what it loses without its prefix, and that 768 numbers aren't taken.
- **Harder:**
    - **the runs compared are brought up to date by hand,** and nothing in CI says when they aren't: recorded again when the knowledge base, the questions or what is embedded change, on a machine that has each model, 4.4 GB of them beside the shipped one; and scored again when the search changes, which the step after this one is to do, on the machine that kept their vectors. Until then their figures, and the table's rows of them, are of the day their files say.
- **What it leaves:**
    - **sixty questions a language:** one question is 0.017. A run one or two questions ahead or behind isn't shown to be better or worse, which is why the shipped model stays where runs are level;
    - **the product sends no prefix:** an installation that names `qwen3-embedding:0.6b` loses six English questions of sixty at the first place by it, one that names `snowflake-arctic-embed2` one in each language;
    - **a model of another length than 1,024 can't be used:** `embeddinggemma`, the smallest that is level, is one;
    - **a build of fewer bits can cost more than a prefix:** `embeddinggemma-2:270m` as Ollama pulls it on Apple silicon lost six Turkish questions at the first place against its `bfloat16` build, sent nothing before a text. Nothing in Actio says which build a name is;
    - **a model with a window of 512 tokens** took prose of the full 1,600 characters, 383 to 402 tokens by its own count. Text that its tokenizer writes as more tokens would be refused, and its document fail: for `bge-m3`, text of that length was 1,603 tokens at the most (ADR 0057, "Measured");
    - **a small knowledge base of one hand:** 245 passages and questions by whoever wrote them, each answered by one section (ADR 0065, "What it leaves"). A model's order on it is not its order on a large one;
    - **never scored:** `qwen3-embedding` at `4b` and `8b`, and any cloud provider's model;
    - **never measured for the models compared:** what each takes beside the chat model while an answer is written, and how many passages a second it embeds. `ollama ps` said what each takes alone, below.
- **How to reverse it:** name another model in `[embeddings]` of `config/models.toml` and of `config/examples/free-cloud/models.toml`, pull it, record its vectors with `make eval-retrieval args=--record`, set the floors in `evals/retrieval/scoring.py` from its figures, and commit its store, results and table with the documentation's lines that name `bge-m3`. In the eval, take away `results/bge-m3.json` and `vectors/bge-m3/`, or the table has two sections as the models file's model's, and give a run of `compared.toml` that has the new model's name another, with its results file: the eval refuses to write the one over the other. In an installation, documents embedded before keep the old model's vectors, which are then compared with the new model's (ADR 0057, "What it leaves"): they are uploaded again. A model that wants a prefix, or gives another length than 1,024, needs the product changed first.

## Measured

On 2026-12-12, on the development machine, an M1 Pro with 16 GB, with Ollama 0.40.16, by the eval as built: `make eval-retrieval args="--record --compared NAME"` for each run of `evals/retrieval/compared.toml`, each from nothing loaded. The knowledge base, the questions and the search are those of ADR 0065: 245 passages, 60 questions asked in English and in Turkish, 393 texts to embed. Every figure is in `evals/retrieval/results/`, a file a run, and `evals/retrieval/RESULTS.md` has them all.

**By the vectors alone, over all kinds of question:** for how many of the 60 questions the section was first, and among the six shown, and the MRR. A run with "prefixed" in its name sent its model what its maker says to; the others sent nothing before a text.

| Run | Numbers | English: first | among six | MRR | Turkish: first | among six | MRR |
|---|---|---|---|---|---|---|---|
| `bge-m3`, the shipped model | 1,024 | 54 | 59 | 0.928 | 55 | 60 | 0.937 |
| `snowflake-arctic-embed2` | 1,024 | 54 | 60 | 0.938 | 53 | 59 | 0.928 |
| `snowflake-arctic-embed2-prefixed` | 1,024 | 55 | 60 | 0.950 | 54 | 60 | 0.939 |
| `qwen3-embedding-0.6b` | 1,024 | 46 | 56 | 0.827 | 43 | 56 | 0.806 |
| `qwen3-embedding-0.6b-prefixed` | 1,024 | 52 | 59 | 0.919 | 44 | 57 | 0.827 |
| `embeddinggemma-300m` | 768 | 55 | 59 | 0.947 | 51 | 57 | 0.893 |
| `embeddinggemma-300m-prefixed` | 768 | 54 | 59 | 0.938 | 56 | 59 | 0.949 |
| `embeddinggemma-2-270m-bf16` | 768 | 51 | 59 | 0.907 | 52 | 57 | 0.895 |
| `embeddinggemma-2-270m-bf16-prefixed` | 768 | 52 | 58 | 0.903 | 55 | 57 | 0.929 |
| `embeddinggemma-2-270m-nvfp4` | 768 | 50 | 59 | 0.896 | 46 | 54 | 0.826 |
| `embeddinggemma-2-270m-nvfp4-prefixed` | 768 | 52 | 59 | 0.915 | 53 | 57 | 0.912 |
| `nomic-embed-text-v2-moe` | 768 | 50 | 58 | 0.892 | 52 | 58 | 0.901 |
| `nomic-embed-text-v2-moe-prefixed` | 768 | 50 | 57 | 0.885 | 52 | 57 | 0.896 |

**What a prefix was worth,** in questions of 60 at the first place, the prefixed run less the other:

- `qwen3-embedding:0.6b`: 6 in English, 1 in Turkish. Of the 14 English follow-ups it put 6 first without its instruction and 12 with it;
- `embeddinggemma`: 5 in Turkish, and one fewer in English;
- `embeddinggemma-2:270m`: in `bfloat16`, 1 in English and 3 in Turkish; in 4 bits, 2 and 7;
- `snowflake-arctic-embed2`: 1 in each language;
- `nomic-embed-text-v2-moe`: none in either, and one question fewer among the six in each, though its card says a text "must" have one.

**What the build of 4 bits cost `embeddinggemma-2:270m`,** against its `bfloat16` build: sent nothing before a text, 1 English question and 6 Turkish ones at the first place, and 3 Turkish ones among the six; with its prefixes, none in English and 2 in Turkish at the first place.

**The codes:** by its vectors alone, every run had the section of each of the ten questions whose only handle is a code among the six, in both languages. First: all ten in both languages for `bge-m3`, for `snowflake-arctic-embed2` with its prefix and for both runs of `embeddinggemma`; nine or ten for the others, but `qwen3-embedding-0.6b`, 9 in English and 8 in Turkish.

**By the product's search,** `both`, the thirteen runs lie close together, whatever their vectors: the section first for 0.633 to 0.733 of the English questions and 0.617 to 0.750 of the Turkish ones, among the six for 0.917 to 1.000 and 0.883 to 0.983. `bge-m3` has 0.667 and 0.700, and 0.917 and 0.983. The highest English figure at the first place, 0.733, is `qwen3-embedding-0.6b`'s, whose vectors alone are the lowest there, 0.767.

**What each model took,** alone:

| Model | In memory, by `ollama ps` | A recording, whole |
|---|---|---|
| `bge-m3` | 689 MB | 19.6 s |
| `snowflake-arctic-embed2` | 689 MB | 20.6 and 19.7 s |
| `qwen3-embedding:0.6b` | 1.2 GB | 23.0 and 22.6 s |
| `embeddinggemma` | 685 MB | 13.8 and 12.8 s |
| `embeddinggemma-2:270m-bf16-text` | 542 MB | 15.8 and 16.1 s |
| `embeddinggemma-2:270m` | 346 MB | 20.7 and 17.7 s |
| `nomic-embed-text-v2-moe` | 589 MB | 13.8 and 14.4 s |

A recording is the model's load, the 393 texts embedded, the throwaway Postgres and the search; a run from recorded vectors, without the model, took 4.6 to 5.1 s. `bge-m3`'s was recorded into a folder outside the repository, by the same code, timed inside its process, and scored what its committed vectors score: the committed store was not written. Both builds of `embeddinggemma-2` ran on Ollama's MLX runner, the others on its llama.cpp one.

**A text of the product's full length:** prose of the knowledge base, joined and cut at 1,402 characters, a passage's most with its heading, and at 1,600, the most that is embedded, in English and in Turkish, sent alone through the product's client, which tells Ollama not to cut. Each of the six models took all four, 310 to 520 tokens by its own count; `nomic-embed-text-v2-moe`, whose window is 512, counted 335 to 402.

**Checked against a script outside the repository,** written before the eval's part was built: it sent the same prefixes through the product's client, padded with zeros itself and scored by the eval's search, and gave the same figures as the runs, for every run.

## Revisions

### 2026-12-12: the runs scored again with the search as the eval set it

This record said that the runs compared are "scored again when the search changes, which the step after this one is to do". That step changed the search ([ADR 0058](0058-a-turn-answers-from-the-documents-attached-on-its-branch.md), revision "the vectors lead, and the words re-rank what they found"): the rankings are fused with the constant 10, where it was 60, and a ranking by vectors weighs four times one by words, where each weighed alike. So each of the thirteen runs was scored again by the eval's runner, from the vectors recorded for this record, none recorded again, and its results file and the table written again. The decision stands: **the shipped models file keeps `bge-m3`, and the product sends no prefix and keeps 1,024 numbers for a passage.**

What no longer holds, each a figure of the search as it was:

- **under "What a model is judged by",** the first way's "as built, the words' ranking moves that figure more than the model does", and under "Measured" the paragraph "By the product's search, `both`, the thirteen runs lie close together, whatever their vectors": with the search as it is, a run's figures by the product's search follow those of its vectors alone: at the first place they are within three questions of sixty in English for every run, and in Turkish for nine of the thirteen, the other four being four or five apart, and the runs that are first and last by the one are first and last by the other in English;
- **under "Which model the shipped models file names",** "The two that are level with it": the two nearest it are ahead of it in one language or both now, as the table below has them, though neither by more than one question in both; and the second way's "level in English, and two questions behind in Turkish at the first place": one behind;
- **under the decision,** "55 of 60 Turkish ones": 54, by the vectors alone. A follow-up's two rankings by vectors are fused by the same constant as the product's search, so the figures by `vectors` moved with it, by a question in the rows that moved, and by two in one, the English questions `qwen3-embedding:0.6b` has among the six, 58 where they were 56. And the two runs' places beside it, "one question ahead in English and one behind in Turkish" and "level in English and one ahead in Turkish", which the table below has anew, with "Each of the two is behind without what it wants: by two Turkish questions and by four": by one and by three;
- **under "Measured",** the table by the vectors alone, and what rests on it, in the rows where a question moved:
    - what a prefix was worth: `qwen3-embedding:0.6b` 7 in English, where it was 6, and of the 14 English follow-ups 13 first with its instruction, where it was 12; `snowflake-arctic-embed2` 2 in English, where it was 1; `embeddinggemma` 5 in Turkish and none in English; `embeddinggemma-2:270m` in `bfloat16` 1 and 2, in 4 bits 1 and 7; `nomic-embed-text-v2-moe` 1 in each language, and two English questions and one Turkish one fewer among the six;
    - what the build of 4 bits cost `embeddinggemma-2:270m`: sent nothing before a text, no English question and 6 Turkish ones at the first place, and 4 Turkish ones among the six, where it was 1, 6 and 3; with its prefixes, none in English and 1 in Turkish at the first place, where it was none and 2;
- **under "What it leaves",** "an installation that names `qwen3-embedding:0.6b` loses six English questions of sixty at the first place by it, one that names `snowflake-arctic-embed2` one in each language": seven, and two English ones and one Turkish one; and "`embeddinggemma`, the smallest that is level": the smaller of the two nearest.

**The runs, scored again:** for how many of the 60 questions the section was first, and among the six shown, by the vectors alone and by the product's search, with its MRR, over all kinds of question.

| Run | Vectors alone, English: first, among six | Turkish | The product's search, English: first, among six, MRR | Turkish |
|---|---|---|---|---|
| `bge-m3`, the shipped model | 54, 59 | 54, 60 | 55, 59, 0.944 | 53, 60, 0.929 |
| `snowflake-arctic-embed2` | 54, 60 | 53, 59 | 55, 60, 0.954 | 54, 58, 0.933 |
| `snowflake-arctic-embed2-prefixed` | 56, 60 | 54, 60 | 56, 60, 0.964 | 52, 59, 0.920 |
| `qwen3-embedding-0.6b` | 46, 58 | 43, 56 | 48, 58, 0.859 | 48, 57, 0.863 |
| `qwen3-embedding-0.6b-prefixed` | 53, 59 | 44, 57 | 54, 59, 0.942 | 46, 58, 0.851 |
| `embeddinggemma-300m` | 55, 59 | 51, 57 | 56, 59, 0.956 | 53, 59, 0.920 |
| `embeddinggemma-300m-prefixed` | 55, 59 | 56, 59 | 54, 59, 0.931 | 55, 60, 0.948 |
| `embeddinggemma-2-270m-bf16` | 51, 59 | 52, 58 | 54, 59, 0.931 | 48, 58, 0.867 |
| `embeddinggemma-2-270m-bf16-prefixed` | 52, 59 | 54, 57 | 52, 59, 0.915 | 50, 58, 0.892 |
| `embeddinggemma-2-270m-nvfp4` | 51, 59 | 46, 54 | 52, 59, 0.917 | 48, 56, 0.854 |
| `embeddinggemma-2-270m-nvfp4-prefixed` | 52, 59 | 53, 57 | 53, 59, 0.931 | 49, 58, 0.883 |
| `nomic-embed-text-v2-moe` | 50, 59 | 51, 58 | 53, 58, 0.920 | 50, 57, 0.885 |
| `nomic-embed-text-v2-moe-prefixed` | 51, 57 | 52, 57 | 54, 59, 0.928 | 51, 57, 0.886 |

**Why the decision stands,** by the rule this record set, a run ahead of the shipped model by more than one question at the first place in both languages and behind in neither among the six:

- **by the vectors alone,** which this record judges by: `snowflake-arctic-embed2` with its prefix is two questions ahead in English and level in Turkish, and has the section among the six for one English question more; `embeddinggemma` with its prefixes is one ahead in English and two in Turkish, and one behind among the six in Turkish. Neither is ahead by more than one in both languages, and each needs what the product doesn't do: a prefix, and for the second a vector of 768 numbers;
- **by the product's search,** which follows the vectors now: `snowflake-arctic-embed2` with its prefix is one ahead in English at the first place and among the six, and one behind in Turkish at both; `embeddinggemma` with its prefixes is one behind in English and two ahead in Turkish at the first place, and level among the six; without them it is one ahead in English, level in Turkish at the first place and one behind among the six there;
- **among the models the product can use as built,** 1,024 numbers and no prefix: `snowflake-arctic-embed2` is level in English and one behind in Turkish at the first place by its vectors alone, where it was two behind; by the product's search it is level in English and one ahead in Turkish at the first place, with the section among the six for one English question more and two Turkish ones fewer.

One question of sixty is 0.017, as this record says under "What it leaves": a run one or two questions ahead in one language isn't shown to be better. The rest of this record stands: what was compared and who was left out, the prefixes and the lengths, the codes, that a build of fewer bits can cost more than a prefix, what each model took in memory and in time, and that the runs compared are brought up to date by hand, which this revision is the first time of.
