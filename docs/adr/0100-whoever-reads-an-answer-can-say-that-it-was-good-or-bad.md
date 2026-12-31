# 0100. Whoever reads an answer can say that it was good or bad

- **Status:** accepted
- **Date:** 2026-12-31

## Context

An installation learns how its models answer from what it can count: how a turn ended, how fast it wrote, what it cost. Whether an answer was any good only its reader knows, and until this record there was nowhere to say so. The page's one hint of it, another answer asked for ([ADR 0092](0092-another-answer-is-asked-for-under-the-conversations-last-answer.md)), is as often the wish to see another.

This record is about keeping what a reader says of an answer, and saying it back to them. What an installation makes of it is its own: nothing in the product reads it.

What the choice had to fit:

- **A conversation is a tree** ([ADR 0012](0012-conversations-as-a-tree-of-messages.md)): an answer may stand on a branch that isn't shown, and be shown again later.
- **A guest's conversations go where the guest goes,** by one statement at a login that names no message (`conversations.move_all`), and a deleted conversation takes everything in it with it.
- **An `article` is the message's words and nothing else,** `Message` is memoized, and a press must draw no answer's words again ([ADR 0091](0091-the-page-goes-between-the-versions-of-a-question-and-of-an-answer.md)).
- **What a stream says of an answer has the shape a read of it has** ([ADR 0014](0014-turns-streamed-in-the-ai-sdks-format.md)).
- **A long conversation has hundreds of answers,** and whatever stands under each stands there hundreds of times.
- **Where a system's few colours take the place of the page's,** nothing may be told apart by a ground or a colour alone ([ADR 0015](0015-the-web-chat-calls-the-api-from-the-browser.md), revision "with forced colours, what stood apart by its ground has a line").

## Options considered

1. **Where it is kept:**
    1. **A column of `messages`.**
        - Pro: no join, and the read has it with the message.
        - Con: a message is written once and never changed, and every press would change one, the row that holds the whole answer; and a question would have the column too.
    2. **A table of its own, a row an answer** (chosen).
        - Pro: a press writes one short row, an answer nothing was said of has none, and an installation reads the table by itself.
        - Con: one statement more in a conversation's read.
2. **Whether the row names the account:**
    1. **It does.**
        - Pro: an account's opinions are found without its conversations.
        - Con: a second place that says whose a conversation is, to be moved at a login, and wrong where it is forgotten.
    2. **It doesn't** (chosen): the conversation says whose it is.
3. **The route:**
    1. **Two, a `PUT` that says it and a `DELETE` that takes it back.**
        - Con: two operations for one member that has three states, and the page's one function of a press would choose between them.
    2. **One `PUT`, whose `rating` may be `null`** (chosen).
        - Con: a body that forgets the member must not read as a taking back. So `rating` is required, and `null` is said on purpose.
4. **When the page shows a press:**
    1. **At once, and back again where the server refuses.**
        - Pro: no wait between the press and the thumb.
        - Con: two truths for that long, the page's and the server's, to be put together again at a refusal, at a read that comes in between, and at a second press. And for a moment it says that something is kept which isn't.
    2. **Once the server has answered** (chosen), as a rename or another version is.
        - Con: a round trip between the two.
5. **Where the buttons stand:**
    1. **In a line of their own,** under the control of the versions.
        - Con: one line more under every answer that has versions, and two quiet rows of buttons there where one has room for both.
    2. **In one line with that control, after it** (chosen).
        - Pro: the control stays where it is, at the left, and where an answer has one version the two buttons stand there in its place.

## Decision

**Under every answer that is over and has something to read, the page has two buttons, "Good answer" and "Bad answer". A press has the API keep that, one opinion an answer, and a press on the pressed one takes it back. A conversation's read says it with the answer, so that it is there after a reload and in another window. Nothing else reads it.**

**What is kept:**

- **A table, `feedback`** (migration 0035): the answer, its conversation, `rating`, `good` or `bad`, which a check holds, and `given_at`, the moment of the request that last wrote the row. The answer is the primary key, so there is one row an answer, and that key serves the read and the cascade: there is no other index.
- **Another opinion takes the first one's place, in the same row, and dates it anew. Taking it back deletes the row.** Nothing is kept of what was said before.
- **One foreign key of two columns,** the conversation and the message, as an attachment has it ([ADR 0058](0058-a-turn-answers-from-the-documents-attached-on-its-branch.md)), so that a row can't name an answer under a conversation it isn't in, and goes with its answer and its conversation by the database's own doing.
- **No account.** So what a guest said is the account's once its conversations are, at a login, with no statement of its own, and stays at a sign-up.

**The route,** `PUT /api/conversations/{id}/messages/{id}/feedback`:

- **It takes `{"rating": "good" | "bad" | null}` and answers with the same,** as it is kept now. `null` takes it back, also where there was nothing; a body without the member, and one with another word, is refused, 422, and changes nothing.
- **By a session, a guest's too, of an answer of the caller's own conversation,** on whatever branch, shown or not. Another account's conversation, a message of another conversation and a question are each a 404, and so is an answer that is still being written, which is no message yet.
- **The answer is held as it is looked at,** `FOR KEY SHARE`, as a document is where a question brings it. A plain look followed by the write fails on the foreign key where the conversation is deleted between the two, a 500; held, the look waits for a delete under way and then finds nothing, a 404.
- **No limit counts it:** it makes one row at the most for each answer there is, and each answer came by a turn, which has limits.

**The read.** A message's metadata has one member more, `feedback`, empty for a question and for an answer nothing was said of. The read asks for all that was said on the branch in one statement. A turn's stream says a message's metadata too, so it says `"feedback": null` of a new answer, which is true of it.

**In the page:**

- **Two buttons, each a thumb,** up or the same turned down, drawn as the page's other pictures are, with the name in its `aria-label` and its `title` and `aria-pressed`. The pressed one is filled, and has the colour of the page's words.
- **In the log, never in the answer's article,** drawn with what the answer took and by its wait: so not while the answer arrives, nor while its words wait for the code that draws them, nor while the page last heard of its turn as running. An answer with nothing to read has none: the control of its versions stands alone there, as before.
- **One truth: what the server last said of the answer,** in a read or in answer to a press. Nothing changes on the page before the server has answered, and then the one message does. While it hasn't, another press under that answer asks nothing, and the buttons aren't disabled, which would take the keyboard off the one that was pressed.
- **It holds nothing back and gives nothing up.** It is no question and no other try: no version is held for it, and it may be done under an earlier answer while the last one is being written.
- **Where it fails, the page says so above the box, and shows what was there before.** At a 404 the conversation is read again and shown as it is, as after a press on another version (ADR 0091), or said to be deleted. But not while an answer is being written in it, or while the page already asks how it stands: that read has no arriving answer, which would leave the page and be read along with a second time. The refusal is said then and nothing is read; a conversation that was deleted is found out by what is under way, since a delete stops the answer first. Where the page is already trying to reach a server that is away ([ADR 0022](0022-turns-that-run-apart-from-their-request.md), revision "the page keeps trying while the server can't be reached, and Stop is there while it only looks"), and the press finds none either, its notice that it keeps trying stands: the words of a request of the reader's own would tell them to do what the page is doing, and would stay once the server is back. A press that the server keeps takes away the notice of the one before it that failed, and no other. A failure that comes after the reader has sent a question, asked again or left the conversation says nothing.

### For an installation

What was said is read from the database. How the models did, each by the name of the model that wrote the answer:

```sql
SELECT turns.answered_by, feedback.rating, count(*)
FROM feedback
JOIN turns ON turns.conversation_id = feedback.conversation_id
    AND turns.answer_id = feedback.message_id
GROUP BY turns.answered_by, feedback.rating
ORDER BY turns.answered_by, feedback.rating;
```

`turns.model` beside it is the model that was asked, where another stood in for it ([ADR 0028](0028-a-model-names-those-that-stand-in-for-it.md)). `answered_by` is empty for a turn that was given up on, whose record doesn't say which model wrote. The answer's words are `parts` of the row of `messages` whose `id` is `message_id`, and its question's those of that row's `parent_id`: they are what people wrote, and whoever may read the database reads them.

## Consequences

- **Easier:**
    - an installation sees which answers its readers found good or bad, by model, by day, and with their words;
    - a later page, count or eval of it has its data from today on.
- **Harder:**
    - **a member more in every message's metadata,** in every stream and read, and a statement more in every read of a conversation;
    - **another element of a conversation that a delete has to take along:** the foreign key does, and a test holds it.

### What it leaves

- **nothing in the product reads it:** no page shows what was said across conversations, no count of it is at `/metrics`, and no model is told of it;
- **one opinion, with no words to it and no history:** why an answer was bad isn't asked, and a changed mind leaves no trace of the first;
- **a deleted conversation takes its feedback with it,** and a guest's goes with the guest, after a day: what an installation wants to keep, it copies out before;
- **a chat on Telegram or WhatsApp can give none:** its messages are answered in another service's window;
- **the route has no limit of its own,** as said above;
- **every answer of a long conversation has seven elements more,** the line, two buttons, and a picture of two elements in each, and two stops for the keyboard. What they cost is measured by the performance run;
- **what was said in another window is there at the next read,** as another window's version is. And of a read and a press under way at once, what is answered last is shown, though the server did the other last: until the next read.

### How to reverse it

In the API: the route `give_feedback` with `GiveFeedback` and `FeedbackOut`, `feedback` of `MessageMetadata` and what `_with_messages` reads for it, all in `actio.api.conversations`; `actio/chat/feedback.py`; `Feedback` in `actio/chat/models.py`, by a migration that drops the table, which loses what was said; then `make openapi`, and the recorded streams again. In the web app: `components/chat/feedback.tsx`; its place in `Took` in `message.tsx`, with the margin of that line back on the control of the versions; `giveFeedback` and its context in `chat.tsx`, where `sayWhyNot` can go back into `branchOf`; `feedbackOf` and `withFeedback` in `lib/chat/messages.ts`; `rateAnswer` in `lib/api/client.ts`; and `ThumbIcon`. Then the last rules of `conventions/api/turns.md` and `conventions/web/answers.md` with their opening words, the tests those name, and the pages that speak of it.

## Measured

On 2026-12-31, on the tree as it was committed.

- **Mistakes planted, one at a time, in a copy of the tree:** 57, each run with the tests that should notice it: 23 in the API's source and its migration, 34 in the page's. 56 failed a test. The one that failed nothing is no fault of this table's own: the model's check was given a third word that the migration's doesn't have, and no test compares a check of a table's model with its migration's, for any table, since Alembic's comparison reads none. The migration's check itself is held, by `test_schema.py`.
- **What a first run of 52 showed, on the code as it was first built, and what became of each of the four more that failed nothing then:**
    - the read's statement named the conversation beside the answers. Nothing can reach that clause, an answer's id being the table's key, so it came out, and `said_of` is handed the answers alone;
    - a migration whose primary key was of both columns had been run with the schema's tests alone. It fails the route's tests, whose write goes by the answer's key;
    - no test held that the thumb of "Bad answer" is the other one turned down. One does now;
    - no test held that a press is no act that asks the server anew. One does now: a version that was asked for before the press is shown all the same.
- **Looked at in three engines,** Chromium 158, Firefox 159 and WebKit 27.2, on the end-to-end stack, whose model is the fake one, 120 observations, none wrong:
    - a button is 24 by 24 px, the line stands 8 px under what the answer took and begins where the answer's words do, and an answer has seven elements for it;
    - a press is one request, shows once that is answered, and moves nothing on the page; the answer's words are as they were;
    - the pressed thumb is filled and has the colour of the page's words, in light and in dark, and is filled where colours are forced;
    - Tab reaches a button, Option+Tab in WebKit, which passes by every control that is no box to type in; the button shows the keyboard by a line of 2 px, Enter and Space press it, and the keyboard stays on it;
    - with two versions the line holds the control and then the two buttons, 151 px of a window of 320, where nothing scrolls sideways, and the control stays where it was pressed when the other version comes;
    - a press under an earlier answer while the last one is being written shows, and the arriving answer comes whole; another window shows it as it opens the conversation; after a reload it is there.
- **Through the shipped model,** on a stack built from this tree, as one guest: "Good answer" pressed under a first answer while the second was being written showed there, and the second came whole; it was there after a reload; "Bad answer" took its place, and a second press took that back; and the conversation's delete left no row of the table.
- **Not measured:** what seven elements an answer cost the frames of a long conversation, which the phase's performance run measures; and how a screen reader says the two buttons and a press.
