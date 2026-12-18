# 0060. A document goes with the last conversation that holds it

- **Status:** accepted
- **Date:** 2026-12-11

## Context

Since [ADR 0055](0055-a-document-is-uploaded-and-kept-in-postgres.md) an account uploads documents, and since [ADR 0058](0058-a-turn-answers-from-the-documents-attached-on-its-branch.md) a question brings them, each attached to it, a row of `attachments`. A document went only when its account deleted it (`DELETE /api/documents/{id}`), or when its account went. A file uploaded and never sent with a question was kept for ever, and so was one whose conversations were all deleted, and each counted against its plan's `documents`: a guest's three. The page built next (4a-5) has no page of documents: a person can only delete a conversation. This record is the step that gives a document an end.

What the choice had to fit:

- **A document may be attached in several conversations,** and on several branches of one, and its attachments go with their message, their conversation or the document (ADR 0058).
- **A question attaches a document in its own transaction,** holding the document's row `FOR KEY SHARE` until it ends, so that a document deleted meanwhile is one not found (`attachments.attach`, ADR 0058); and the document's own delete takes its attachments with it, by the database's cascade.
- **A conversation's delete is the route's transaction,** and the conversation's row is held by it: a turn holds a conversation first, then the documents it attaches (`turns.ask`).
- **A file is uploaded before its question is written,** and has to be read and embedded before a question may bring it: the largest document was `ready` 4.6 minutes after its upload on the development machine ([ADR 0057](0057-a-documents-passages-are-embedded-a-batch-a-job-and-compared-without-an-index.md)).
- **The worker already runs scheduled jobs that work through rows a batch a run,** each taking its batch by a statement of its own, `FOR UPDATE SKIP LOCKED`, and never waiting for a row ([ADR 0024](0024-background-jobs-in-a-queue-in-postgres.md)).
- **A turn's record names the documents its model was shown,** by their ids, names and headings, and keeps them when a document is deleted ([ADR 0059](0059-a-turns-record-says-the-passages-its-model-was-shown.md)).
- **No migration, and no new dependency.**

## Options considered

**When a document goes:**

1. **Never but by its owner's delete, or its account's, as built.**
    - Con: a file uploaded and never sent stays for ever, and so does one whose conversations are all deleted, each holding a place of its plan's number; and a person who can only delete conversations, as on the next page, can never free one.
2. **With the first of its conversations that is deleted.**
    - Con: a document another conversation holds would go from under it: that conversation's next question would be answered without it.
3. **With the last conversation that holds it,** when no attachment names it any more. Chosen.

**How a conversation's delete takes them:**

1. **One statement,** `DELETE … WHERE id IN (…) AND NOT EXISTS (its attachments)`.
    - Con: measured, begun while a question elsewhere held the document's row and had written its attachment, it waited, and after that question's commit deleted the document, and its new attachment with it: the statement asked its question before it waited, and Postgres doesn't ask again for a row that was only held (under [Measured](#measured)).
2. **The rows held first, waiting for each, then the delete as a second statement that asks again.**
    - Con: measured to keep both in that race, but a wait is a deadlock when the document's owner deletes it at that moment: a conversation's delete has deleted its attachments by then and waits for the document's row, while the document's own delete holds the row and its cascade waits for those attachments. Measured, Postgres found the deadlock after a second and ended the document's own delete with an error (under [Measured](#measured)). It would also wait for a reading or an embedding that holds the row.
3. **The rows held without a wait, `FOR UPDATE SKIP LOCKED`, then the delete as a second statement that asks again.** Chosen: a row held elsewhere is passed over, waiting for nothing, and left to the job below; a row taken can be attached by nothing until the transaction ends.

**What clears away a document that no attachment names:**

1. **Nothing.**
    - Con: an upload nobody sent stays, and so does a document a conversation's delete passed over.
2. **The account's next upload,** before it counts.
    - Con: an account that uploads nothing more keeps them, and an upload would delete inside its own transaction, under the account's row, up to 78 ms a document as measured.
3. **A scheduled job of the worker, every ten minutes, a batch a run,** in the form of the guests' sweep. Chosen.

**After how long:**

1. **At the job's next run.**
    - Con: a file is uploaded before its question is written, and read and embedded before a question may bring it: the job would delete it before its question could.
2. **A day.**
    - Con: an upload nobody sends holds a place of its plan's number for a day, which is as long as a guest lives.
3. **An hour.** Chosen: room for the largest document to be read and embedded and a question written, and a place held an hour at the most.

**What the plan counts:**

1. **Only the documents some question brought.**
    - Con: the uploads nobody sent would be bounded by the pace alone, 60 an hour of up to 10 MB each, kept for the hour.
2. **Every document of the account, sent or not, as built.** Chosen.

**What a turn's record keeps of a deleted document:**

1. **As it is:** its id, its name and the headings of each passage shown, until its conversation is deleted (ADR 0059). Chosen: the answers of that conversation hold far more of the document's words than the headings do, and both go with the conversation; and with this step a document usually goes with its last conversation, record and all.
2. **Its name and headings taken out** when the document is deleted.
    - Con: every record that names it would be written again at each document's delete, found by a search of a JSON column that no index serves; and the conversation's answers would still quote the document.

## Decision

**A document goes when no question's attachment names it any more: with the last conversation that holds it, whose delete takes it, or, held by none, once an hour has passed since its upload, by a job of the worker's every ten minutes, a batch a run. Neither ever waits for a document's row: one held elsewhere is passed over, and left to the job. The owner's own delete, the plan's count, a guest's login and a turn's record are as they were.**

**A conversation's delete** (`conversations.delete`, so that whatever deletes a conversation does it, in the route's transaction, nothing committed in between):

1. the ids of the documents its questions brought, on every branch, each once: one statement by `attachments.conversation_id` (`attachments.brought_in`);
2. the conversation, as before: its messages, turns and attachments go with it;
3. only when the first step found any (`attachments.let_go`): those documents' rows, the account's own, by `id IN (…) AND user_id = :the conversation's account`, `ORDER BY id`, `FOR UPDATE SKIP LOCKED`, a statement of its own; then, of the rows taken, those that no attachment names are deleted, by a second statement that asks it itself, `… AND NOT EXISTS (SELECT 1 FROM attachments …)` (`attachments.delete_unattached`, the job's too). Never one statement for both, and never a wait for a document's row.

So a document another conversation of the account holds stays, by the second statement's question; a document whose row something else holds at that moment, a question attaching it elsewhere, its own delete or a job of its, is passed over and left to the job; another account's document, which an attachment may name though the attach never writes one, is never touched, the account's id being in the statement, as in every lookup of what belongs to an account. The order of the locks is the conversation first, by its delete, then documents, as `turns.ask` takes them. A conversation whose questions brought no document sends one statement more than before, the look, and nothing to `documents`.

**The job,** `clear-away-documents` (`worker.CLEAR_AWAY`), `*/10 * * * *`, listed beside the sweep. Its handler, `worker.clear_away_documents(resources, clock)`, opens a session, runs the rule, commits, and says one `info` line only when it cleared some, with the count alone: `cleared away documents no conversation holds: 2`. The rule is `attachments.clear_away(db, now=…, limit=CLEARED_A_RUN)`, in `actio.chat.attachments`, the one module that knows both `Attachment` and `Document`, since `actio.knowledge` names no table of `chat`. It never commits, and goes by the `now` it is given:

- **the batch,** a statement of its own: the ids of the documents with `uploaded_at <= now - KEPT_UNSENT_FOR` that no attachment names (`NOT EXISTS`), `ORDER BY uploaded_at, id`, `LIMIT`, `FOR UPDATE SKIP LOCKED` of the documents' table. Its own `NOT EXISTS` keeps the batch's places for documents it may clear;
- **then the same second statement** as a conversation's delete, `delete_unattached`, which asks again.

`KEPT_UNSENT_FOR` is an hour, and `CLEARED_A_RUN` 100, as the guests' sweep takes, each delete 1 to 78 ms as measured, 34 to 47 ms for the largest a document can be. Every state alike, `waiting`, `embedding`, `ready` and `failed`, and any account's: a file uploaded and never sent, a `failed` one nobody deleted, and what a conversation's delete passed over. A document's reading or embedding that finds its document gone ends well already (`documents.read`, `embedding.embed`), and doesn't change. It is safe to repeat and to run beside itself, as every handler has to be: what one run took, another skips, and a batch done is not found again.

**Unchanged:** `DELETE /api/documents/{id}`; `documents.keep`, which counts every document of the account, sent or not; `documents.move_all`, which hands a guest's documents to its account at its login, sent or not, so that the unsent ones are cleared by their own upload's time; a turn's record, `Turn.passages`; the reading and the embedding; `attachments.attach`; the tables. No migration, no setting, and no member of any answer: the descriptions say how long a document is kept, the upload's, the conversation's delete's and a question's `documents`.

## Tests

- **a conversation's delete** (`apps/api/tests/test_documents_end.py`): a document its question brought taken with its bytes, its passages and its attachment, in four statements, the look, the conversation's delete, the rows taken by a statement of their own, `FOR UPDATE SKIP LOCKED` in the order of their ids, and the delete that asks whether an attachment names them; a document brought on two branches and one brought by two questions of one branch, each read once, both taken; the account's upload that no question brought, however old, and a document of another of its conversations, left; another account's document that an attachment of the conversation names, written by hand, left; a document whose row another transaction holds as an attach does, passed over under a time limit, the conversation gone all the same, and the job clearing it once the hour is over and not a microsecond before; a conversation whose questions brought none, two statements, one more than before, and none to `documents`; given the held row of a document an attachment names, the second statement deleting nothing;
- **through the API** (the same file): the route's delete, after which the document is 404 and the list is without it; the plan's place freed, an upload refused at the plan's number and kept after the delete; a document two conversations brought, left by the first's delete with the second's attachment, the second's next question shown its passages, and taken by the second's delete; the descriptions;
- **the job's rule** (the same file): a document no question brought, uploaded exactly an hour before the time given and earlier, in each of the four states, cleared with its bytes and passages, and one uploaded a microsecond later kept; a document an attachment names kept whatever its age; a batch of two, three held documents older than the rest taking no place in it, the two oldest of those nothing brought cleared in one run whatever the order of their ids, and the newest in the next; a run's two statements, the batch taken `FOR UPDATE SKIP LOCKED` with its own `NOT EXISTS`, and the delete that asks again; of 101 documents a hundred cleared by a run that is told no other number; a row another transaction holds skipped without a wait, the rest cleared; two runs at once, the second begun while the first holds its batch, each document cleared once and neither failing; the time given, never the database's clock, a document of a month ago and one a century ahead; a guest's and a lasting account's;
- **the worker** (`test_worker.py`): the job listed every ten minutes, the list's test counting five now; run by the clock it is given, a century ahead, with one line of the count; and nothing said when it cleared none;
- **the whole stack** (`apps/web/e2e/documents.spec.ts`): a guest's document, `ready`, brought by a question in each of two conversations, still there after the first's delete, and gone, 404 and listed no more, after the second's.

## Consequences

- **Easier:**
    - a person who deletes the conversations that brought a document deletes the document, and frees its place in the plan, with no page of documents;
    - an upload nobody sent, and a document that failed, no longer stay for ever;
    - a document deleted with its last conversation takes the turns' records that named it along, since they go with that conversation.
- **Harder:**
    - a conversation's delete sends one statement more, and two more again when its questions brought documents, each document's delete 1 to 78 ms as measured, inside the route's transaction;
    - a file has to be sent with a question within the hour of its upload;
    - the worker has one job more every ten minutes: Procrastinate's three lines a run, 432 a day.
- **What it leaves:**
    - **a document that two conversations shared, deleted at the same moment, stays** until the job's next run after its hour: up to an hour and ten minutes after its upload, or ten minutes when it is older (under [Measured](#measured)). The first delete holds its row and still sees the other's attachment, and the second passes over the held row;
    - **a question that brings a document in the very moment the document's last conversation is deleted may be refused 404,** as for a document that isn't there, where before this step it was answered: when the delete took the document's row first, the question's attach waits for it and then finds no row; when the attach held the row first, the delete passes over it and the document stays;
    - **a document stuck `waiting` or `embedding`, with no job left** (ADR 0056 and ADR 0057, "What it leaves"), is cleared by the job too, an hour after its upload, since no question could bring it: its owner's delete is no longer the only way out;
    - **a question written for longer than an hour after its file's upload is refused 404,** as for a document that isn't there, and the file is uploaded again;
    - **a document uploaded for later use by a program is gone after the hour** unless a question brought it;
    - **the plan's count holds a place for an upload nobody sent,** for up to that long;
    - **a conversation deleted in the very moment a question of its own brings a new document leaves that document to the job:** the look read the documents before the question's attach committed;
    - **a document deleted is gone for good,** with no way back, whether its owner, its last conversation's delete or the job deleted it;
    - **the job's first runs on a database that kept documents before this step clear every one that no question brought,** a hundred a run. No released version kept documents: 0.3.0 has none.
- **How to reverse it:** `attachments.brought_in`, `let_go`, `clear_away`, `delete_unattached`, `KEPT_UNSENT_FOR` and `CLEARED_A_RUN`; `conversations.delete` back to the conversation alone; `worker.CLEAR_AWAY`, its listing and `clear_away_documents`; the descriptions, then `make openapi`; the tests above, the end-to-end test among them, and the list's test of the worker back to four every ten minutes; the rule in `conventions/api/documents.md`, with its opening words in `apps/api/AGENTS.md`, and the row of `apps/api` in `conventions/layout.md`; the revisions of ADR 0055, ADR 0058 and ADR 0024. No migration to undo. The documents deleted meanwhile stay deleted.

## Measured

The supervisor's, 2026-12-11, on the development machine, a MacBook Pro M1 Pro, by scripts outside the repository, the machine's load as said with each.

**What Postgres does with a document's row,** 17.11 in the pinned image (`pgvector/pgvector:0.8.7-pg17`), a throwaway database at migration 0024, two connections through psycopg, each statement written by hand. In the first four rows a question attaches the document as `attachments.attach` does: its row taken `FOR KEY SHARE`, its attachment written, and its transaction left open. What another transaction did meanwhile:

| The other transaction | What happened |
|---|---|
| One statement, `DELETE FROM documents d WHERE d.id = :d AND NOT EXISTS (SELECT 1 FROM attachments a WHERE a.document_id = d.id)` | It waited for the attach, and after its commit deleted the document, and the new attachment with it |
| The row `FOR UPDATE`, then that statement | It waited at the first, held 1 row, and the second deleted none: the document and its attachment stayed |
| The row `FOR UPDATE SKIP LOCKED` | No row, after 1.7 ms |
| One statement, `SELECT … WHERE NOT EXISTS (its attachments) FOR UPDATE` | It waited, and after the attach's commit gave the row, as one that no attachment names |

- **One statement asks its question as of its start,** and Postgres doesn't ask it again for a row that was only held meanwhile, in a delete or in a statement that takes rows: so whatever takes the rows, the delete after it asks again.
- **While a document's row was held `FOR UPDATE`,** a bare insert of an attachment of it waited, its foreign key taking the row `FOR KEY SHARE`, for the 0.7 s it was given; and the attach's own lookup `FOR KEY SHARE` waited, and found no row once the delete had committed, which `attach` answers as a document that isn't there.
- **`ORDER BY id … FOR UPDATE SKIP LOCKED` takes rows in the order of their ids:** its plan is `LockRows` over `Sort`.
- **Two conversations that shared a document, each deleted by the two statements, the second before the first's commit:** the first held the row and deleted none, the other's attachment being there still for it; the second took no row. The document was left, with no attachment.
- **A wait is a deadlock.** A conversation's delete, its attachment gone with it and not committed; then the document's own delete, begun in a second transaction; then the first asking for the document's row `FOR UPDATE`: Postgres found a deadlock after 1.0 s and ended the document's own delete with an error, and the document stayed, with no attachment. With `FOR UPDATE SKIP LOCKED` in its place, the conversation's delete took no row and was done after 10 ms, and the document's own delete went through.

**A document's delete,** one statement with its commit, each document made anew by SQL, its vectors written by an `UPDATE` of the probe's own; the same database; the load 6:

| The document | Three deletes |
|---|---|
| 10,000 passages of 197 characters, each with its vector, and 10 MB of bytes that don't compress: the largest a document can be | 47, 41 and 34 ms |
| 1,666 passages of 1,187 characters, each with its vector, and 10 MB | 13, 11 and 78 ms |
| 244 passages of 263 characters, each with its vector, and 1 MB | 2, 3 and 2 ms |
| 10 passages of 1,187 characters, each with its vector, and 1 MB | 2, 1 and 2 ms |

**The job's batch statement,** in the same database, over 100,000 documents uploaded two hours and more before, each brought by a question of its own, 1,000 conversations of 100 questions, the tables analysed; the medians of seven, the load 6:

| The documents | The statement | Rows |
|---|---|---|
| Every one attached | 26.3 ms (25.2 to 30.9) | 0 |
| And 500 more that nothing brought, with 500 of the last hour | 25.7 ms (24.8 to 29.3) | 100 |

- Its plan is a hash anti join of two sequential scans, of `documents` and of `attachments`, then a sort: no index is added for it.
- A conversation's documents by its id, 100 rows: 1.30 ms.

**On the development machine's stack,** built from this step's tree (`make up`), with the shipped models, as a guest, by a script that asks as a program would:

- **The job, on documents uploaded under the code before it:** a Markdown file, `ready`, and a file that begins as a PDF and is none, `failed`, were uploaded and brought by no question; an hour and 26 seconds after the first's upload the worker started with this step's code, ran the job at once for the ten-minute mark just past, and cleared both, and a third that an earlier step's look had left the day before: `cleared away documents no conversation holds: 3`, the job's run 0.011 s. Both answered 404 afterwards, and a document of the day before that a conversation holds stayed.
- **A document two conversations hold:** a question brought it in each, and each was answered from its passages; the first conversation's delete left it, 200, and the second's next question was answered from it still; the second's delete took it, 404, and the list was empty.
- **The plan's place:** a guest's three uploads kept and a fourth refused 409; one question brought the three, its conversation's delete emptied the list, and the fourth was kept.

## Revisions

### 2026-12-18: the job leaves the installation's knowledge base

A document may belong to no account now, one of the installation's knowledge base ([ADR 0080](0080-an-installations-knowledge-base-is-documents-of-no-account-which-a-channels-chats-are-answered-from.md)), which no question brings, since the attach looks a document up by the account's id. Left as it was, the job would clear the whole knowledge base an hour after its load. So the batch takes an account's documents alone: its statement asks `user_id IS NOT NULL` too, and "Every state alike, … and any account's", under "The job", holds of an account's documents, as it was written. A document of the knowledge base goes with the next load, which replaces it, or with `actio knowledge --none`. A conversation's delete is as it was: no attachment names such a document, and `let_go` takes the account's own alone. The rest of this record stands.
