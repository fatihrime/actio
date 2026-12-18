# 0080. An installation's knowledge base is documents of no account, which a channel's chats are answered from

- **Status:** accepted
- **Date:** 2026-12-18

## Context

Phase 5 brings Velora Cycles' support bot: a chat on Telegram answered from the installation's own help pages, as a support desk answers from its handbook. Until this step the installation's bot answered a chat as the page answers a guest with no documents ([ADR 0077](0077-a-telegram-chat-is-a-guest-whose-messages-are-fetched-by-the-apis-process.md)): a chat brings no file, and a document is an account's, uploaded through the page ([ADR 0055](0055-a-document-is-uploaded-and-kept-in-postgres.md)). This record is the step's first part: the installation's knowledge base, how it is loaded, and a channel's turn that searches it. Who the bot says it is, and a person asked for, come next (5b-2).

What the choice had to fit:

- **A document is kept, read in a process of its own, cut into passages and embedded by the worker's jobs** ([ADR 0055](0055-a-document-is-uploaded-and-kept-in-postgres.md), [ADR 0056](0056-a-document-is-read-in-a-process-of-its-own-and-cut-into-passages.md), [ADR 0057](0057-a-documents-passages-are-embedded-a-batch-a-job-and-compared-without-an-index.md)), and a turn's documents are searched for its question before it begins, in one order written once ([ADR 0058](0058-a-turn-answers-from-the-documents-attached-on-its-branch.md), [ADR 0022](0022-turns-that-run-apart-from-their-request.md), revision of 2026-12-17). All of it has tests: a knowledge base that took another way would need its own.
- **The search, the passages' blocks and the paragraph a model is told were measured on this knowledge base,** Velora's help pages in English and in Turkish ([ADR 0065](0065-the-search-is-scored-on-a-knowledge-base-of-the-repositorys-own.md), [ADR 0058](0058-a-turn-answers-from-the-documents-attached-on-its-branch.md)): they stay as they are, to the character.
- **What belongs to an account is looked up with the account's id, in the statement itself** ([ADR 0055](0055-a-document-is-uploaded-and-kept-in-postgres.md)): a document no account owns must be reached by none.
- **A chat is a guest of its own,** made with its first message and deleted 30 days after its last ([ADR 0077](0077-a-telegram-chat-is-a-guest-whose-messages-are-fetched-by-the-apis-process.md)): nothing a chat's guest owns lasts, and no guest's documents are another's.
- **The worker clears away, every ten minutes, a document no question brought an hour after its upload** ([ADR 0060](0060-a-document-goes-with-the-last-conversation-that-holds-it.md)).
- **Whoever runs an installation has its terminal and `make`,** as for an account's plan (`make plan`, [ADR 0020](0020-usage-limits-on-turns.md)); Actio has no administrator's page.
- **One person maintains it:** no new table, no new dependency.

## Options considered

1. **What the knowledge base's documents are:**
    1. **Documents of no account, `documents.user_id` null** (chosen): the same tables, the same jobs and the same search; no account's lookup finds one, since each compares the account's id, which a null never equals; and nothing counts them against a plan.
    2. **The documents of an account of the installation's own:** a row of `users` that is no person, which a login, the guests' sweep or `actio plan` would have to pass over, and whose documents every chat's turn would search as another account's.
    3. **A table of their own:** a second set of rows, jobs and tests for what the first set does already.
2. **How it is loaded:**
    1. **A command, `actio knowledge FOLDER`, which replaces the whole knowledge base with the folder's files** (chosen), run by `make knowledge` where the API runs: a folder is how help pages are kept, and replacing all of it leaves nothing of an earlier load behind.
    2. **A route and a page:** an administrator, whom Actio doesn't have.
    3. **A folder the API reads as it starts:** every start would read and embed it again, or compare what changed.
3. **What a channel's turn searches:**
    1. **Its branch's documents and the knowledge base's `ready` ones, in one search** (chosen): the search that was measured, given more document ids.
    2. **The knowledge base apart, its passages fused with the branch's:** a second search, and a fusion that was never measured.
4. **An outline of the knowledge base before the passages:**
    1. **None** (chosen): the ten help pages' headings were 844 tokens more a turn, and the shipped model named a passage of the question's section less often after them ([ADR 0058](0058-a-turn-answers-from-the-documents-attached-on-its-branch.md), revision "an outline of each document stands before its passages").
    2. **The outline of each document, as a branch's has:** the same cost, at every chat's turn.

## Decision

**A document of no account is the installation's: its knowledge base, kept, read and embedded as an uploaded document is. One command replaces it with a folder's files, says what it holds, or empties it. A channel's turn searches it for its question beside its branch's documents, in one search, and its model is shown the passages found, with no outline; a turn of the page never does. No account's route or function reaches one.**

- **The table:** `documents.user_id` may be null (migration 0027). No new table, column or index: the index on `user_id`, `uploaded_at` and `id` holds the nulls too. Going back deletes the knowledge base's documents.
- **The module,** `actio.knowledge.base`, which never commits and reads no clock: `put(db, files, new_id=…, now=…)`, the knowledge base's one writer, deletes every document of no account, with its bytes and passages, and keeps each file as a document of no account, `waiting`, with its bytes' row and the job that reads it, by `documents.write`, which `documents.keep` calls once it has counted an account's documents; under an advisory lock of its own, so that two loads at once go one after the other. `held(db)` gives its documents, by name then id, each with how many passages it has, in one statement, and `searched(db)` the ids of the `ready` ones, in one statement. `FILES_AT_MOST` is 100, and `BYTES_AT_MOST` 100 MB, what the files of a load may be together.
- **No account reaches one,** by construction: `documents.one`, `passage`, `delete_one`, `listed`, `keep`'s count and `move_all`, and `attachments.attach` and `let_go`, each compare `Document.user_id` with the account's, and are as they were. So `GET /api/documents` lists none, `GET` and `DELETE /api/documents/{id}` and a passage's read answer 404, and a question that names one in `message.documents` is refused as one that names a document that isn't there.
- **The clearing-away leaves them:** `attachments.clear_away` takes a batch of an account's documents alone, `user_id IS NOT NULL`. A document of the knowledge base goes with the next load, or with `--none`.
- **The command,** `actio knowledge [FOLDER | --none]`, beside `actio plan`, of the settings `ACTIO_DATABASE_URL` and the models file alone (`KnowledgeSettings`):
    - **`actio knowledge FOLDER`** reads every regular file under the folder, at any depth, whose name doesn't begin with a dot and that lies in no folder whose name does, in the order of their paths, segment by segment, never following a link: each named by its file's name, made one line (`documents.cleaned`), its kind told by its bytes (`documents.kind_of`). Refused, in one line that names the folder or the file by its path under it, status 2, nothing changed: no folder; no such file in it; more than 100; files that are together more than 100 MB, counted as they are read, in their order; a file that is empty, longer than 10 MB by its size before it is read, of no kind Actio reads, or whose name is nothing once made one line; and a models file that names no model that embeds texts, since nothing loaded would ever be `ready`. Then `base.put` and its commit, and it says how many documents it kept and how many they replaced, and that the worker reads and embeds them.
    - **`actio knowledge`** says what it holds: how many documents and passages, then a line a document, its state, a failed one's reason, its passages and its name; that it holds none, and how to load one; and past 20,000 passages, the most a conversation's documents may have (`search.PASSAGES_AT_MOST`), that a search compares every one. It writes nothing.
    - **`actio knowledge --none`** empties it, and says how many went.
    - The database away is status 1, and so is one at another migration, as for `actio plan`. File names are printed, the installation's own on its own terminal; nothing of a file's content is.
- **`make knowledge`,** beside `make plan`: `make knowledge` lists, `make knowledge dir=FOLDER` loads, `make knowledge args=--none` empties. While the API's container runs, a folder is handed to a one-off container of the API's service, mounted read-only, and the rest is asked of the running one; otherwise the command runs natively. The target checks first that `dir` is a folder: Docker would make a missing one.
- **The turn,** `starting.begin(..., knowledge=True)`: in its first read, where it looks whether the turn has documents, it reads the knowledge base's `ready` ones (`base.searched`). With any, the question is embedded and searched as a turn with documents is, by the same texts, the follow-up's second one among them, within `SEARCHED_WITHIN`, over the branch's documents followed by the knowledge base's, in one `search.find`; with none ready and none on the branch, nothing is embedded and the turn is asked as before, to the character. A document of the knowledge base deleted between the look and the search has no passage found, and refuses nothing. The outline stays the branch's alone, and `turns.show` records the passages found on the turn's row, as for any turn. Refused as a turn with documents is: no model that embeds, `NotSearchedHereError`; a question that can't be embedded, `CantBeSearchedError`, never answered without the knowledge base.
- **Only a channel's turn searches it:** `replies._turn` passes `knowledge=True`, and nothing else does; the page's route never does, and a page's turn in an installation with a knowledge base is shown none of it.
- **What a chat is told** when its question couldn't be embedded: `starting.CANT_BE_LOOKED_UP`, "What you asked can't be looked up right now. Try again in a moment.", since `CANT_BE_SEARCHED` speaks of the documents of the conversation, which a chat has none of. `NOT_SEARCHED_HERE` stays as it is.

## Consequences

- **Easier:**
    - an installation answers its channels from its own pages: `make knowledge dir=evals/retrieval/kb/velora` loads Velora's, and the bot answers from them;
    - a load is one command, and a load that went wrong is undone by loading again;
    - the knowledge base is read, embedded and searched by code that was measured and is tested already.
- **Harder:**
    - a channel's turn with a knowledge base embeds its question, about 50 ms on the development machine (ADR 0057), and searches every passage of the knowledge base: about 10 ms a thousand;
    - a turn shown six passages costs a chat's guest more credits than one shown none, on the guests' plan;
    - the column that said whose a document is may now be null, and every new lookup of an account's documents has to compare it with the account's id, as all of them do.

### What it leaves

- **who the bot says it is, and a person asked for:** the next step (5b-2);
- **the numbers an answer cites,** `[1]`, lead nowhere in a Telegram chat: no list of the sources is sent;
- **the paragraph a model is told says that the person attached documents to the conversation,** which a chat's person didn't: it stays as it was measured;
- **a load reads and embeds every file again,** and until each is `ready` the chats are answered from those that are, or from none; a file that didn't change isn't recognised;
- **a load holds every file in the command's memory at once, and writes them in one transaction:** so its files are 100 MB together at the most, ten of the longest, where a hundred of them would be 1 GB, and the API's container, which the command runs in under `make up`, has 512 MB;
- **one knowledge base an installation:** none for a single channel or bot, and no second one;
- **nothing bounds the knowledge base's passages but its 100 files and their 100 MB,** each file of 10,000 passages at the most: a search compares them all;
- **a chat is still a guest on the guests' plan;**
- **no route and no page for the knowledge base:** the command alone.

### How to reverse it

`replies._turn` without `knowledge=True` answers the chats as before, and `actio knowledge --none` empties the knowledge base. In the code: `actio.knowledge.base`, `documents.write` back into `keep`, `knowledge` of `starting.begin` and of `found_for`, `searched_anyway` of `_words_searched`, `CANT_BE_LOOKED_UP`, the clearing-away's `user_id IS NOT NULL`, `actio knowledge` in `actio.cli` with `KnowledgeSettings` and `DatabaseSettings`, `make knowledge`, migration 0027 down, which deletes the knowledge base's documents, `docs/guides/knowledge-base.md`, the rule in `conventions/api/documents.md` with its opening words in `apps/api/AGENTS.md`, and the tests that hold them.

## Measured

On 2026-12-18, on the development machine (an M1 Pro with 16 GB), the stack as `make up` runs it, the shipped models file: `granite4:micro` and `bge-m3` on Ollama.

- **Velora's ten help pages, loaded** (`make knowledge dir=evals/retrieval/kb/velora`): 10 documents, 245 passages, 21 to 35 a page, every one `ready` 18 s after the load, asked every 2 s.
- **A load of the most bytes,** ten text files of 10 MB, 100 MB together:

    - natively, on a throwaway Postgres: kept in 1.7 s, the command's largest resident size 213 MB (`/usr/bin/time -l`), ten documents and ten jobs;
    - in the one-off container `make knowledge` uses, of 512 MB: nine such files and a tenth of random bytes, 100 MB, were read whole and refused for the tenth's kind, status 2, in 1.9 s, and the container wasn't killed. The transaction of 100 MB wasn't run in the container: it would have left ten documents of 10,000 passages each to the stack's worker.
- **Four questions through the maintainer's bot,** from their phone, 15:39 to 15:41 UTC, while the test suites ran on the same machine, which the times include:

    | Question | Passages shown | Input tokens | Output tokens | Credits | First word after | Whole answer after |
    |---|---|---|---|---|---|---|
    | "When can I return a Velora bicycle?" | 6 | 1,906 | 197 | 674 | 10.2 s | 16.1 s |
    | "And how long does refund take?" | 6 | 2,073 | 89 | 608 | 7.4 s | 10.0 s |
    | "Lumo'nun yeşil rengi var mı?" | 6 | 2,224 | 77 | 633 | 6.2 s | 8.5 s |
    | "What is the capital of France?" | 6 | 2,408 | 10 | 612 | 6.7 s | 7.0 s |

    Each turn `completed`, answered by the shipped model. The first said 30 days from delivery, the bike's state and the shops, as the returns page does, with `[1][2]` after its sentences; the second, the follow-up, 14 days after the item reaches the workshop, to the way it was paid; the third answered in Turkish that the Lumo comes in sage green, cream and black, as the Turkish models page does; the fourth answered "The capital of France is Paris [0].", a number of no passage. In each turn the same section in English and in Turkish took two of the six places at least once. On the guests' plan of the shipped file, 25,000 credits a session, that is some 40 such questions a chat a session.

- **The tests,** on the tree as handed over: 7,730 of Python (8 skipped, 1,003 s) and 1,474 of the web app pass, with the builds and `make lint`. The end-to-end tests weren't run: the step changes no route, nothing a turn streams, no container and nothing of the fake model, and the end-to-end stack has no bot.
- **Mistakes planted** in a copy of the tree, one at a time, 41: every account's lookup made to find a document of no account, the clearing-away without its condition, a load that deletes everything or nothing, the reads' filters and orders, a page's turn that searches the knowledge base, a channel's that doesn't, the outline, the refusals, the log, and the command's refusals and bounds. 37 of the first 39 failed a test. The two that failed none got one each: the order of the documents searched, whose test's ids sorted as its names did, and a question answered again at the next start, which nothing held to be searched in the knowledge base. 41 of 41 on the tree as handed over.
- **The review** found that a load within the bounds as first built, 100 files of 10 MB, would not fit the container the command runs in under `make up`: hence `BYTES_AT_MOST`, with the measurements above.

## Revisions

### 2026-12-18: a chat's model is told who it is, and of the passages in a chat's words

Since [ADR 0081](0081-a-channels-model-is-told-whom-it-answers-for-and-of-its-passages-in-a-chats-words.md), a channel's turn is told that it is the AI assistant of whom the installation answers for (`ACTIO_CHANNELS_ANSWER_FOR`, "this service" where it names nobody), in the place of "You are a helpful assistant.", and, shown passages, `context.CHAT_PASSAGES` in the place of `PASSAGES`: the passages are the help pages', and an answer is asked to mention neither them nor their numbers. So two items of "What it leaves" are answered there, the numbers an answer cites, which led nowhere, and the paragraph that said the person attached documents, and the first item's half, who the bot says it is; a person asked for is still the next step's (5b-2b). Under "Context", the paragraph a model is told stays as it was measured, to the character, for a page's turn alone; and under "Decision", a chat's turn with nothing ready in the knowledge base is no longer asked "as before, to the character": nothing is embedded and it is shown no passage, as before, and its model is told who it is. Under "Measured", the model the stack ran was the shipped one, `qwen3.5:4b-q4_K_M`, which the four turns' rows name, not `granite4:micro`: a slip of that day's writing. The rest of this record stands.
