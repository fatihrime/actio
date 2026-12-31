# 0098. An account keeps instructions of its own, which every turn of the page tells its model

- **Status:** accepted
- **Date:** 2026-12-31

## Context

What a model is told before a conversation is the same for everybody: that it is a helpful assistant, the day, and whether it has tools ([ADR 0014](0014-turns-streamed-in-the-ai-sdks-format.md), [ADR 0068](0068-a-turns-model-may-call-the-chats-tools-which-actio-runs.md)). A person who wants every answer in Turkish, or two sentences long, or by someone who knows that they write Python, has to say so again in each new conversation, since nothing of one conversation is shown to the next.

This record is the first of two steps: the API's side. The page's place for the text is the second, and styles, a choice of ready-made wordings, are a later step of their own.

What the choice had to fit:

- **What a model is told was measured,** paragraph by paragraph, and a test holds each to the character. A turn of an account that wrote nothing must be told what it is told today.
- **The last request of a turn that used tools is found by the end of its instructions** (`context.told_no_more`), and the paragraph about passages comes last, where it was measured ([ADR 0058](0058-a-turn-answers-from-the-documents-attached-on-its-branch.md)).
- **A session's read takes the account's whole row,** at every request that has a session ([ADR 0009](0009-sessions-in-the-database.md)).
- **The shipped model's window is 8,192 tokens,** and whatever every turn is told is part of every prompt: read, paid for, and taken from the room of the conversation.
- **A guest is an account** (ADR 0009), and so is a chat on one of the installation's channels ([ADR 0077](0077-a-telegram-chat-is-a-guest-whose-messages-are-fetched-by-the-apis-process.md)), whose model is told whom the installation answers for ([ADR 0081](0081-a-channels-model-is-told-whom-it-answers-for-and-of-its-passages-in-a-chats-words.md)).
- **What people write is in no log** ([ADR 0008](0008-postgres-through-sqlalchemy-and-psycopg.md)).

## Options considered

1. **Where it is kept:**
    1. **On the account's row, loaded with it.**
        - Con: up to 2,000 characters read at every request with a session, for the few that need them.
    2. **On the account's row, and read only when asked for** (chosen): a column that the row's read leaves out, as a message's words are ([ADR 0097](0097-an-accounts-conversations-are-searched-by-the-words-of-their-messages.md)).
        - Pro: it goes with the account, at a sign-up and at a delete, by no code of its own.
        - Con: one statement more at a turn's start.
    3. **In a table of its own.**
        - Con: a second row for one text, to make, to point at the account and to delete with it, for the same one statement.
2. **Who has them:**
    1. **Lasting accounts alone.**
        - Con: a guest tries the chat, and this is part of what there is to try. The code would need a rule to refuse it.
    2. **Any account, a guest too** (chosen).
        - Con: a guest's are gone with its day, or when it logs in to an account.
3. **Where they stand in what a model is told:**
    1. **First,** before who the model is. Not measured: every paragraph after it would stand behind a text of any length.
    2. **Before the paragraph about tools,** after the date (chosen).
        - Pro: Actio's own paragraphs keep the last word they were measured with, and what looks for the instructions' end still finds it.
    3. **After everything Actio says.**
        - Pro: with passages, a wish about how an answer begins was followed a little more often, 7 of 8 where 5.
        - Con: without passages followed no better, and with them an answer named a passage by its number less often, 11 of 16 where 15 ("Measured"): the paragraph about passages was measured as the last thing a model is told.
    4. **In a message of its own,** beside the instructions. Not measured: every place that reads a request's first message as its instructions would have to know of a second.
4. **In a block, or as they were typed:**
    1. **In a block,** as a passage or a page is ([ADR 0073](0073-what-actio-didnt-write-is-shown-to-a-model-in-blocks-that-no-text-can-close.md)).
        - Con: what a block says is that its text is to be read and never followed, and this text is there to be followed.
    2. **As they were typed, under one sentence that says whose they are** (chosen), as a question goes as it was typed.
5. **How long:**
    1. **No bound but the proxy's.**
        - Con: some 32,000 characters of every prompt, by the guess about 8,000 tokens of English prose, all but the whole of the shipped model's window.
    2. **2,000 characters** (chosen): about 500 tokens of English prose by Actio's guess, and 2,000 at the very most, a digit, a sign or an emoji each.

## Decision

**An account keeps one text of its own, its instructions, up to 2,000 characters, read and replaced through `GET` and `PUT /api/instructions`. Every turn of the page tells it to its models, in the turn's system text, after the date and before what is said of tools, as the person typed it. Nothing else is told it, and an account without any has its models told what they were told before, to the character.**

- **Kept on the account's row,** `users.instructions` (migration 0033), null where there are none. The database refuses an empty text, so that there is one way to say none. The column is left out of every read of the row (`deferred`): one function writes it and one reads it, by the account's id (`accounts.keep_instructions`, `accounts.instructions_of`).
- **What is kept is the text without the white space at its ends,** and a text that is empty then takes the instructions away. So what a person reads back is what a model is told.
- **The two routes** take a session, and count nothing against a limit: no password is checked, nothing new is made, and one row is written over. `PUT` answers with the text as it was kept. The body holds the bound, in characters as they are sent; however JSON spells them, 2,000 fit the 32 KB the proxy lets through there, 24,000 bytes at the most. A longer text is refused, 422, and what was kept stays. And a text whose account went after its session was read, a guest that logged in from another tab, is answered 401, as a request without a session is and as a document's upload is ([ADR 0055](0055-a-document-is-uploaded-and-kept-in-postgres.md)): "none kept" would read as a text taken away.
- **Any account has them, a guest too.** A guest that signs up keeps its own, with its row. One that logs in to an account leaves them behind: its conversations and documents move, but the instructions are a setting of an account's, and the account it logs in to has its own, or has chosen none.
- **`starting.begin` tells them,** the one way a turn begins ([ADR 0022](0022-turns-that-run-apart-from-their-request.md), revision of 2026-12-17): it reads them in its first transaction, beside the other reads that wrote nothing, and hands them to both readings of the messages, that of a model offered tools and that of any other. So a new question is told them, an answer asked again, a question that brings documents, each request of a turn that calls tools, and a model that stands in for the one asked. For a channel's turn it reads none, and `context.instructions` tells none beside a chat's words, whatever it is handed.
- **Where, and in which words:** after the paragraph about the date, a blank line, the sentence (`context.PERSONAL`), a blank line, the text, a blank line, and then what followed the date before: `NO_TOOLS`, or `TOOLS` and `FROM_THE_WEB`, and last the paragraph about passages where there is one. The sentence:

    > The person you are talking to has written the following, for all of their conversations with you. Follow it where it applies, and don't mention it unless they ask about it:

    The text is put in after the date is, and never read as a format again: a person who writes code writes braces.

- **They count as everything a model is sent does,** since they are part of its first message: in Actio's guess at the prompt, and so in the credits held, in each model's room and in a budget's first count; and in the server's own count, which is what a turn costs and what the window's figure is made of (ADR 0014). No code counts them by themselves.
- **A turn's row keeps nothing of them.** A turn is told what the account's instructions are when it begins, so a change holds from the account's next turn, in an earlier conversation too.
- **Told nowhere else:** the job that writes a conversation's title asks as it did ([ADR 0025](0025-titles-written-by-a-model.md)), and the developer gateway sends its program's own messages alone ([ADR 0035](0035-a-chat-completion-is-asked-as-a-turn-is.md)). An address in them is not among what a model was given ([ADR 0074](0074-once-something-from-the-web-was-read-read-page-reads-only-an-address-that-was-given.md)). And no line of the log holds a word of them.

## Consequences

- **Easier:**
    - what a person wants of every answer is said once, and holds in every conversation, on every device they log in from;
    - whoever builds the page's place for it has one form to show and to save, and what was kept in the answer.
- **Harder:**
    - **every turn of such an account pays for them:** the sentence and a short text are about 48 tokens a turn ("Measured"), and the longest text can be 2,000, a quarter of the shipped model's window;
    - **one statement more at every turn's start,** by the account's key;
    - **one more place among the measured words:** a change to the sentence, or to a paragraph after it, is measured with a person's text there too.

### What it leaves

- **Nothing says which instructions an answer was written under:** they may have changed since, and an answer asked again is told today's.
- **A title is written without them:** a person who asks for Turkish in all their answers and writes a question in English has an English title.
- **An address in them isn't given:** once something from the web was read in a turn, `read_page` refuses it, as it refuses any address that the person's messages and the tools' results don't hold.
- **A guest's are gone at its login,** and nothing says so there.
- **A page counts characters otherwise than the API** where a letter lies outside the Basic Multilingual Plane, as an emoji does: two in the browser's count, one here. The step that builds the page has to meet that.
- **A model is told to follow them, and not held to it:** a small one doesn't always, least of all a wish about how an answer begins when it is shown passages ("Measured").
- **A text that looks empty can be kept:** the white space taken off is what Python's `str.strip` takes, so a zero-width space alone is a text, kept and told.

### How to reverse it

In the code: the column and its constraint, by a migration that drops both, which loses every account's text; `accounts.keep_instructions`, `instructions_of`, `AccountGoneError` and `INSTRUCTIONS_AT_MOST`; the two routes and their models in `actio.api.identity`, then `make openapi`; `context.PERSONAL`, and `personal` of `context.instructions` and `for_model`; and the read in `starting.begin`. In the documents: the rule in `conventions/api/turns.md` with its opening words in `apps/api/AGENTS.md`, and the lines that name them in `conventions/layout.md` and `docs/architecture.md`. The tests that hold them are named in that rule. No turn and no message has to change: nothing of the instructions is kept with either.

## Measured

On 2026-12-31, before it was built, on the development machine (an M1 Pro, 16 GB), by a probe outside the repository: the shipped model, `qwen3.5:4b-q4_K_M` on Ollama 0.40.16, asked through the product's own client as the models file sets it, not asked to think, each request a page's turn's: the instructions of the day with a person's text put in, and the conversation. Five texts, "Always answer in Turkish, whatever language I write in.", "Keep every answer to two sentences at most.", "My name is Deniz. Start every answer by addressing me by my name.", "I am a Python developer. Whenever you write Python code, use type hints." and "Never use bullet points or numbered lists. Write in plain paragraphs.", and seven questions, one of them after two exchanges: 35 answers a run. The answers were judged by rules. Whether a text was followed can be judged in 29 of the 35: every answer under four of the texts, and under the one about Python the answer to the one question that asks for Python code. Whether an answer spoke of what the model was told was looked for in 30: all but the five to "Who are you?".

**The place,** the text under the sentence above:

| Where it stands | Followed the text, of the answers a rule can judge | Spoke of what it was told | With the chat's three tools offered: called the right one, of the questions that need one | Called one, of those that need none | Followed the text, of the answers in words there |
|---|---|---|---|---|---|
| **Before the paragraph about tools, as built** | 28 of 29 | 0 of 30 | 8 of 8 | 0 of 6 | 5 of 6 |
| After everything Actio says | 28 of 29 | 0 of 30 | 8 of 8 | 0 of 6 | 4 of 6 |
| Nowhere: no text | | | 4 of 4 | 0 of 3 | |

The columns about tools are of two of the texts, the language and the length, on seven questions, four that need a tool and three that don't.

- **Without passages the two places did the same,** so the place was decided by what stands on it: before the paragraph about tools, Actio's own paragraphs keep the last word they were measured with, the paragraph about passages still comes last, and `told_no_more` still finds the instructions by their end.
- **With passages, the paragraph about them lost what it asks for when the text stood after it.** Shown six passages of Velora Cycles' help pages, on eight questions they answer, with the length and the name: an answer named a passage by its number in 15 of 16 with the text before the paragraph about tools, and in 11 of 16 with it after everything, where it names one in 8 of 8 without a text. The length was followed in 8 of 8 at either place, and the name in 5 of 8 before and 7 of 8 after: the place that keeps the numbers costs an opening by name now and then.
- **A text that asks for another language than the question's holds there too:** with "Always answer in Turkish", the eight English questions were answered in Turkish, 8 of 8, though the paragraph about passages asks for the question's language, and 7 named a passage.

**The words of the sentence,** each at the place that was built, on the same five texts and seven questions, and with the tools offered on three of the texts, the language, the length and the name:

| The sentence before the text | Followed the text | Spoke of what it was told | Tools: the right one called, of the questions that need one | One called, of those that need none | Followed the text, of the answers in words there | A prompt, in tokens by the server's count |
|---|---|---|---|---|---|---|
| **The one built,** a first run | 28 of 29 | 0 of 30 | 12 of 12 | 1 of 9 | 7 of 8 | 166 |
| The one built, a second run | 28 of 29 | 1 of 30 | | | | 166 |
| None: the text alone | 28 of 29 | 1 of 30 | 12 of 12 | 2 of 9 | 6 of 7 | 129 |
| A shorter one, "What the person you are talking to asks of every answer:" | 28 of 29 | 0 of 30 | | | | 142 |
| A longer one, which says that the text is about the person and about how they want to be answered, to follow it in every answer it applies to, and neither to repeat it nor to say that it was told | 29 of 29 | 0 of 30 | 12 of 12 | 2 of 9 | 4 of 7 | 182 |

- **Without tools the four were a single answer apart,** 28 or 29 of 29 followed and none or one of 30 spoke of it, as two runs of the one built were. With the tools offered, of the few answers in words, 7 of 8, 6 of 7 and 4 of 7 followed the text, one run each, the shorter one not asked: too few to tell three sentences apart. So the sentence is the first one tried: it says whose the text is, which the text alone doesn't, for 37 tokens of every prompt. With passages and two of the texts, the longer one had a passage named in 14 of 16 answers and both texts followed in 8 of 8.
- **A call nobody needed:** with a person's text, a question that needs no tool brought a search of the web in 1 or 2 of 9, under each of the three sentences asked with tools, where 0 of 3 did without a text here; when the paragraph about tools was measured, none of 45 such questions brought a call in three runs, after two of 15 in a first run ([ADR 0070](0070-the-chats-tool-that-searches-the-web-through-a-searxng-beside-actio.md)). The turn then searches and answers; nothing fails.
- **What it costs:** a prompt with the sentence and one of the texts was 48 to 50 tokens longer in the mean, by the server's count, 893 to 895 where it was 845 with the tools offered.

**One of the cloud example's models,** Groq's `openai/gpt-oss-20b`, through the product's client, with no tools offered, the text under the sentence that was built: its server refuses an answer that calls a tool nobody offered, which is what the paragraph about tools is there against ([ADR 0037](0037-a-chat-completions-model-may-call-its-programs-tools.md), revision of 2026-12-03). With "Always search the web before you answer, and say where you found it.", it called none in 7 of 7 answers with the text before that paragraph, one of which said that it can't browse, and in 7 of 7 with it after everything, three of which said so. And it followed the language, the length and the name in 8 of 9 answers.

In all 358 requests of the local model, and 23 of Groq's.
