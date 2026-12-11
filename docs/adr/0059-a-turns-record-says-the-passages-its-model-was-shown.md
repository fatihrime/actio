# 0059. A turn's record says the passages its model was shown

- **Status:** accepted
- **Date:** 2026-12-11

## Context

Since [ADR 0058](0058-a-turn-answers-from-the-documents-attached-on-its-branch.md) a turn of the chat answers from the documents attached on its branch: six passages at the most are found for its question and shown to its model, numbered from 1, before the question, and the model names those it used by their numbers, as `[1]`. Nothing said afterwards which passages those were: a `[2]` in an answer named nothing a reader could find, and a conversation's read didn't say which documents a question brought. A later step (4a-5) shows both on the page; this one makes the API say them.

What the choice had to fit:

- **The stream is the AI SDK's** ([ADR 0014](0014-turns-streamed-in-the-ai-sdks-format.md)), read by the `ai` package the web app pins, 7.0.166, and its chunks and a message's parts are that library's, as it reads them.
- **The turn's record already travels where it is needed:** the stream's first chunk, `start`, carries it as the message's metadata, the last carries it again as it was recorded, the read says it beside each answer, and `unanswered` says it for a turn that wrote none.
- **A turn that wrote nothing has no message,** and so no parts: one whose model failed before a word, or that was stopped while it waited ([ADR 0014](0014-turns-streamed-in-the-ai-sdks-format.md)).
- **Every part of an answer is counted as written:** what goes back to a model, how much of its window a conversation takes (`tokens_after`), what a turn given up on keeps of its draft ([ADR 0022](0022-turns-that-run-apart-from-their-request.md)).
- **A document is its owner's to delete,** and its delete takes its passages and its attachments with it ([ADR 0055](0055-a-document-is-uploaded-and-kept-in-postgres.md), ADR 0058).
- **What people wrote stays out of the log,** a document's name and its headings among it.
- **The shipped local model,** `qwen3.5:4b-q4_K_M`, names passages by small numbers: what it does with others was measured (below).

## Options considered

**Where it is said:**

1. **The `ai` package's own part for a source, `source-document`.**
    - Con: read in the installed package, a `source-document` chunk becomes a part of `sourceId`, `mediaType`, `title`, `filename` and `providerMetadata` alone, whatever else the chunk holds: a passage's number, page, heading and position would travel in `providerMetadata`, which is a provider's.
    - Con: a part exists only where a message does, so a turn that wrote nothing could say none of it; and it would have to be threaded through the answer, its draft, its ending and everything that counts an answer's parts, where a part that isn't the model's words must never be counted as written.
2. **A data part of Actio's own, `data-…`,** which the library keeps as a part.
    - Con: the same two as above, but for the provider's member.
3. **The turn's record.** Chosen: what a turn's model was shown is a fact of the turn, as its model and its counts are, known when it begins, and the record is said from the stream's first chunk to its last, in the read and by a stop. No chunk of a new kind, and nothing that counts parts changes.

**What is kept of a passage:**

1. **Its text, whole.**
    - Con: six passages of full length are 7,200 characters an answer, in the stream and in every read of the conversation; and a document's delete would leave its text behind in every conversation that was shown it.
2. **Its text, cut** to its first words.
    - Con: the same, smaller, and a part of a passage that says nothing by itself.
3. **Where it is from alone:** its number, its document's id, name and kind, its position, page and heading. Chosen: the document is its owner's, and a later step gives the page a way to read one passage of a document.

**The passages' numbers,** measured on the shipped local model, `qwen3.5:4b-q4_K_M`, asked directly, each conversation a first answer of the model's own and then second questions (under [Measured](#measured)): in a first probe 36 second answers of 6 conversations, 12 for each way of numbering; in a second, 48 second answers of 12 conversations, the passages numbered from 1 each turn, 24 for each way the first answer goes back:

1. **Numbers that go on through a conversation,** so that an earlier answer's `[3]` never names another passage. Not built: of 12 second answers numbered from 1 again, 11 named exactly the right passages, and one copied its first answer's ending, `[3]`, where the right passage was now number 1; numbered on from 7, the same 11 of 12, and that one answer wrote `[3]` again, then a number of no passage it was shown; numbered from 115, as a twentieth question's would be, 2 of 12, the others writing `[17]` for 117, an old number, or none. It cures nothing, and past two digits the model can't name them.
2. **Earlier answers going back without their numbers,** so that no old number is there to copy. Not built: of 24 second answers, with the first answer going back as the model wrote it, its number in it, 21 named exactly the right passages and 1 named none; with it going back without its number, 16 of 24, and 7 named none. Taken out, the model leaves its own out more often.
3. **From 1 each turn, earlier answers going back as they were written.** Chosen: as built in ADR 0058.

## Decision

**A turn keeps, on its row, where each passage its model was shown came from, written once when it begins, and its record says them from the stream's first chunk on. A conversation's read says the documents each question brought.**

**The column** (`turns.passages`, migration 0024, written by hand): `JSONB`, nullable, a JSON list in the order shown, each item:

| Member | What it is |
|---|---|
| `number` | The number the model was shown the passage under, which its answer names it by in square brackets: its block's number |
| `document_id` | The document's id |
| `document_name` | The document's name, as it was when the turn began, as it is stored: not as the block's opening line writes it, where `"` and `<` are replaced |
| `document_kind` | `pdf`, `docx` or `text` |
| `position` | Which of the document's passages it is, from 0 |
| `page` | The page of a PDF it begins on; null for the other kinds |
| `heading` | The headings above it, outermost first, joined by ` > `, as stored; null for a passage under none |

Null for a turn shown none, and for every turn recorded before. Never the passage's text.

- **Read and written through one class,** `actio.chat.turns.Shown`, which checks the shape both ways, as `draft` is through `turns.Draft`: `turns.show(turn, found)` writes it, and `turns.shown_to(turn)` reads it. A value this code can't read, as another version's, reads as none shown, with one warning that names the turn's id and nothing of the value: never a failed read of a conversation.
- **Written once, when the turn begins,** in `start_turn`, after the search (`found_for`) and before the `start` chunk is built, only when passages were found. No ending writes it (`_end` doesn't touch it), so a turn stopped, failed, interrupted or given up on keeps it.
- **One place numbers the passages,** `context.numbered`, for the blocks (`context.shown`) and for the record, so that the two can't disagree: from 1 each turn, as built in ADR 0058, and earlier answers go back to a model as they were written, their numbers in them.
- **A record of what was shown:** no foreign key, nothing cascades to it. A document deleted is named still, by the id and the name it had.

**What the API says:**

- **`TurnOut.passages`,** required, empty for a turn shown none, a list of `ShownPassage`, built in `TurnOut.of` from the turn's row: wherever a turn's record is said, the stream's `start` and its `finish` or the `message-metadata` of a failed turn, the read's answers and `unanswered`, and `POST …/cancel`. No chunk of a new kind is streamed, and `actio.api.ui_stream`, the message's parts, `Answer`, `Draft` and `Ending` don't change.
- **`MessageMetadata.documents`,** a list of `DocumentOut`, the documents a message brought, in the question's order; empty for an answer, and for a question that brought none, whose turn searched an earlier question's; empty by default, so the stream's metadata says `"documents": []`. A document deleted is no longer among them: its attachment went with it. `GET /api/conversations/{id}` and `PUT …/branch` read them in one statement for the branch that is shown, whatever its length, by the attachments' conversation and the branch's message ids, joined with `documents`, inside the read that `conversations.hold_still` holds (`attachments.by_message`, which `attachments.of_branch` stands on: one statement's text for both).

## Tests

- **the record and the stream** (`apps/api/tests/test_turns_documents_api.py`): every member in the order shown, a PDF's passage with its page and heading and a note's with neither, held to the blocks of the request the model got, their numbers, order, documents, pages, headings and texts; a name and a heading with `"` and `<` as stored, while the block has them replaced; `start` and `finish`, and `start` and a failed turn's `message-metadata`, the same list; a turn that wrote nothing, its `unanswered`; a turn stopped, the stop's answer; a turn given up on, the read after it; a turn without documents, `[]`, its column null and nothing embedded, and a turn whose documents were all deleted before it began, `[]`; a question answered again, its own, and the earlier answer its own when its branch is shown again; a document deleted after the turn, named still, and its question's documents empty; a value another version wrote, none said, one warning by the turn's id with no word of the value, the read 200; the row holding what `turns.show` writes and nothing else, a shape it can't take refused; and each bound of the shape by itself, a number of 0, a position below 0, a page of 0, a kind there isn't and a heading that is no text, each a record that can't be read;
- **the read's documents** (the same file): a question that brought two, both in its order, each as `GET /api/documents/{id}` says it, an answer and a later question none, a branch beside it its own when `PUT …/branch` shows it; a question's three in the order of their positions after two of them changed places, which is neither the order their rows were written in nor the documents' own; a guest's after its login; the same number of statements for a branch with no document, with one question that brought two, and with several;
- **the table** (`test_schema.py`, `test_tables.py`): migration 0024 up, null for the turns there were, down keeping them, up again; the models and the migrations agreeing;
- **the description** (the same file, and the tests that hold `apps/api/openapi.json` and `apps/web/lib/api/schema.d.ts`);
- **the recorded streams** (`test_turn_fixtures.py`): every one recorded again, `"passages":[]` in each turn's record and `"documents":[]` in each message's metadata the whole difference; two new, `passages.sse`, a turn whose question brought two documents and whose model was shown passages of both, and `with_documents.json`, that conversation read back; read by the web app with the real `ai` package (`tests/contract/turn-stream.test.ts`): the passages from the first state on, before any text, and at the end, the parts the answer's text alone, and the read taken as the library's own kind of messages;
- **the whole stack** (`apps/web/e2e/documents.spec.ts`): the read says the document under its question and the first answer's first passage, number 1, the section's heading; after the document's delete, the question's documents empty and the first answer's passages naming it still.

## Consequences

- **Easier:**
    - an answer's `[2]` names a passage the page can find, by its document and its position, from the stream's first chunk on;
    - a conversation's read says which documents each question brought, as the page shows them under it (4a-5);
    - what a turn was shown is kept whatever became of it, and a document's delete leaves none of its passages' text behind.
- **Harder:**
    - every turn's record is a member longer, and every message's metadata, in the stream and the read: `"passages":[]` and `"documents":[]` where there are none, and for each passage shown its document's name and its heading, which may be 255 and 200 characters, twice in a stream;
    - the read takes a statement more, whatever the branch's length, and a turn that is shown passages one more when it begins, the passages written after its row;
    - a column that only one class may read and write: a version that changes the shape has to read the old one, or say none of it.
- **What it leaves:**
    - **the passage's text is not said:** a later step gives the page a way to read one passage of a document, while the document is there;
    - **a document deleted is named still, and so are its headings:** the record keeps the name it had when the turn began and the headings above each passage shown, which are words of the document's own, until its conversation is deleted;
    - **a model now and then ends an answer with an earlier answer's number,** which names another passage now: seen once in 36 second answers numbered from 1, the 12 of the first probe of the numbers and the 24 of the second;
    - **the follow-up question's search** (ADR 0058, "What it leaves") is the next step's;
    - **the page draws none of it yet** (4a-5).
- **How to reverse it:** migration 0024 down, which drops the column; `Turn.passages`, `Shown`, `show`, `shown_to` and `context.numbered`, with `shown` numbering by itself again; `TurnOut.passages` and `ShownPassage`, `MessageMetadata.documents`, `attachments.by_message` and its call in `_with_messages`, then `make openapi` and the recorded files recorded again; `passages: []` in `apps/web/tests/fake-api.ts`; the tests above; the rule in `conventions/api/documents.md`, with its opening words in `apps/api/AGENTS.md`.

## Measured

The supervisor's, 2026-12-11, on the development machine, a MacBook Pro M1 Pro, the machine's load as said with each.

**The numbers a model names** (the shipped local model, `qwen3.5:4b-q4_K_M` on Ollama 0.40.16, its window 8,192, not asked to think, 300 tokens an answer at the most, asked directly with the chat's own instructions and the paragraph of ADR 0058). The English handbook of ADR 0058's probe. A conversation is a first question about a model's chain, with six passages before it, the chain's section at the first, second or third place and five long passages of other models; then a second turn as the product sends it: the first question without its passages, the model's own first answer as it wrote it in that run, and a second question with six other passages before it. Two second questions: one about the same model's brakes, whose section stands at another place than the chain's stood at; and one about the brakes that goes on "And remind me how often its chain is to be oiled.", whose six passages hold the brakes' section at the place the chain's had, and the chain's two places on. An answer is right when the numbers it names are exactly those of the passages that hold what it says.

The second turn's passages numbered three ways, 6 conversations, each second question once a numbering; the load 3.3 to 5.6:

| The second turn's passages are numbered | The brakes alone, of 6 | The brakes and the chain again, of 6 | Of 12 |
|---|---|---|---|
| From 1 again, as built | 5 | 6 | 11 |
| On from 7 | 5 | 6 | 11 |
| From 115, as a twentieth question's would be | 2 | 0 | 2 |

The one answer that was wrong from 1 ended as its first answer had, with `[3]` on a line of its own, where the brakes' section was number 1; numbered on from 7, the same conversation's answer ended with `[3]` too, a number of no passage it was shown. From 115, nine of the ten wrong answers named a number of no passage shown: a number's last two digits, `[17]` for 117, a passage's place among the six, `[1]` for 115, and once the first answer's own number; one named none.

Whether the first answer goes back with its number, the passages numbered from 1 each turn, 12 conversations, each second question once either way; the load 4.3 to 5.2:

| The first answer goes back | The brakes alone, of 12 | The brakes and the chain again, of 12 | Of 24 | Named none |
|---|---|---|---|---|
| As the model wrote it, its number in it, as built | 11 | 10 | 21 | 1 |
| Without its number | 6 | 10 | 16 | 7 |

What was taken out is a number in square brackets, or a row of them, that follows no letter, digit, `)` or `]` and is followed by no `(`, with the white space before it. Of the three answers that were wrong as built here, one named no passage, one named the chain's and not the brakes', and one named two passages more than it used; none carried an old number over. So of 36 second answers as the product sends them, the 12 and the 24, 32 named exactly the right passages, and one ended with its earlier answer's number.

**A conversation's read, in statements,** counted by the test's own listener: 6 with no document, with one question that brought two, and with three questions of which two brought one each: the look for a stale turn, the conversation held still, the branch, the versions, the attachments with their documents, and the turns that wrote the answers. With the new read taken out, 5. **A turn, in statements,** by a listener on every connection, from its request to its stream's end: one that brought a document sent 30, two of them `UPDATE turns`, the passages after the row's insert and then the ending; one without documents sent 25, with the ending's alone.

**On the development machine's stack, after the build,** asked as a program would, with the shipped models; the load 5.6 to 8.1, tests running beside it. A guest uploaded the handbook, 244 passages, and a PDF of one passage, and asked a question that brought both:

- the stream's first line, `start`, said six passages in the turn's record, all the handbook's, each with its number, its position and the path of its headings, and was 1,830 bytes; its last, `finish`, said the same six, 1,854 bytes. Of a turn in a conversation without documents the two were 720 and 742 bytes, with `"passages":[]`: six passages of a document whose name is 14 characters and whose headings are 22 to 26 made each line about 1,110 bytes longer. Both streams held the same kinds of chunk;
- the answer named `[1]`, which the record says is the handbook's passage 4, under "Velora UR-632 > Chain care";
- the read said both documents under the question, each `ready`, none under the answer, and the six passages in the answer's turn;
- the next question of the branch, "And when do its brake pads need changing?", which brought none, was shown six other passages by its record, the brakes' sections of three other models and three sections on warranty, and its model said the documents don't hold the answer: the follow-up's search, which ADR 0058 leaves, seen on the stack;
- the first question answered again said the same six in a record of its own;
- a turn stopped at its first chunk: the stop answered `stopped` with the six passages that chunk had said, and the read's `unanswered` said them;
- the handbook deleted: the read said the PDF alone under the question, and the answer's turn named `handbook-en.md` and its headings still;
- a question that brought the PDF alone was shown its one passage, `"page": 1` and no heading in the record, and named it `[1]`.
