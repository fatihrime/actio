# 0099. An account chooses a style, a ready-made way of answering, which every turn of the page tells its model

- **Status:** accepted
- **Date:** 2026-12-31

## Context

An account keeps instructions of its own, up to 2,000 characters that its owner writes, and every turn of the page tells them to its model ([ADR 0098](0098-an-account-keeps-instructions-of-its-own-which-every-turn-of-the-page-tells-its-model.md)). Whoever wants short answers, or ones that explain themselves, has to find the words for it, and which words a small model goes by is something few people know. That record left it to a later step: styles, a choice of ready-made wordings. This is that step.

What the choice had to fit:

- **What a model is told was measured,** paragraph by paragraph, and a test holds each to the character. A turn of an account that chose nothing must be told what it is told today, with instructions of its own and without.
- **A turn's last request is found by the end of its instructions,** and the paragraph about passages comes last (ADR 0098, "Context").
- **A turn's start reads the instructions by one statement of its own,** and a session's read, at every request, leaves them out (ADR 0098).
- **What every turn is told is part of every prompt:** read, paid for, and taken from the room of the conversation.
- **The page is used in a window 320 px wide too,** where the row of the box a question is written in, and the line under it, have no room left for another choice.
- **A guest is an account** ([ADR 0009](0009-sessions-in-the-database.md)), and so is a chat on one of the installation's channels ([ADR 0077](0077-a-telegram-chat-is-a-guest-whose-messages-are-fetched-by-the-apis-process.md)), whose model is told whom the installation answers for ([ADR 0081](0081-a-channels-model-is-told-whom-it-answers-for-and-of-its-passages-in-a-chats-words.md)).

## Options considered

1. **Whose the choice is:**
    1. **A question's,** a member of a turn's request, as the chat's tools are ([ADR 0072](0072-the-page-has-a-switch-for-the-chats-tools.md)).
        - Pro: it is changed beside the box, from one question to the next.
        - Con: it needs a place in the box's row or in the line under it, which have none at 320 px. And it would be the browser's, chosen again on every device.
    2. **The account's, beside its instructions** (chosen).
        - Pro: it holds on every device, in every conversation, and what a person wants of every answer is in one place.
        - Con: changing it means leaving the conversation. What stood in its box is kept, and is there again on coming back ([ADR 0095](0095-a-question-not-yet-sent-is-kept-with-its-conversation.md)).
2. **How it is read and saved:**
    1. **By a route of its own.**
        - Con: a second read before the place can be shown, and two saves, of which one can fail, behind one button, or a second button.
    2. **As a second member of the instructions' resource,** `GET` and `PUT /api/instructions` (chosen).
        - Pro: one read, one save and one statement for both.
        - Con: a program that puts a text and doesn't know of styles takes the style away, since a `PUT` replaces the whole.
3. **Where the names of the styles are held:**
    1. **In the database too,** by a check constraint, as a document's kind is.
        - Con: a style added or taken out needs a migration, and one taken out needs every row that holds it changed first.
    2. **In the code alone** (chosen).
        - Pro: a name the code no longer has is read as none, and breaks no row.
        - Con: nothing in the database says that a name is one there is.
4. **Where the paragraph stands in what a model is told:**
    1. **After the paragraph about the date, before the person's instructions** (chosen).
        - Pro: the person's own words come after the ready-made ones, so that where the two disagree the person has the later word; and Actio's own paragraphs keep the last word they were measured with.
        - Pro: measured, the person's text was followed more often there: a wish about how an answer begins in 22 of 24 answers where 17, and one about its length in 21 of 24 where 18 ("Measured").
    2. **After the person's instructions,** before the paragraph about tools.
        - Con: a ready-made paragraph has the later word over what the person wrote, and took it: beside "Concise", an answer began with the person's name in 3 of 8 where 7.
    3. **After everything Actio says.** Not tried again: the person's instructions there cost the paragraph about passages what it asks for (ADR 0098, "Measured").

## Decision

**An account, a guest's too, chooses one of three styles, `concise`, `explanatory` and `formal`, or none, in the place where it writes its instructions. The style is kept beside them, read and saved with them through `GET` and `PUT /api/instructions`, and every turn of the page tells its one paragraph to its models, after the date and before the person's own instructions. Nothing else is told it, and an account without one has its models told what they were told before, to the character.**

- **Kept on the account's row,** `users.style` (migration 0034), null where there is none. The database refuses an empty text, so that there is one way to say none, and holds no list of the names. The column is left out of every read of the row (`deferred`), as the instructions are.
- **The names live with the account,** `accounts.Style`, and the paragraphs with what a model is told, `context.IN_STYLE`, by the same names: a test holds that each name has a paragraph and that there is no other. A name on a row that the code no longer has is read as none, and told to nobody.
- **One statement writes the text and the style, and one reads both** (`accounts.keep_instructions`, `accounts.instructions_of`), each giving the two together (`accounts.Instructions`). A turn's start makes no statement more than it did.
- **`PUT` replaces both.** `style` left out, or `null`, is no style. Neither takes the other away: an empty text with a style keeps the style and no text, and a text without a style keeps the text. A name there is none of is refused, 422, and nothing changes, the text sent with it neither. The rest is as the instructions have it: no limit counts the routes, and an account that went meanwhile is answered 401 (ADR 0098).
- **Any account has one, a guest too.** A guest that signs up keeps its own, with its row, and one that logs in to an account leaves it behind.
- **`starting.begin` alone tells it,** with the instructions and as they are told: to both readings of the messages, that of a model offered tools and that of any other. So a new question is told it, an answer asked again, each request of a turn that calls tools, and a model that stands in for the one asked. For a channel's turn it reads none, and `context.instructions` tells none beside a chat's words, whatever it is handed.
- **Where, and in which words:** after the paragraph about the date, a blank line, the style's paragraph, a blank line, and then what followed the date before: the sentence and the text of the person's instructions where there are any, `NO_TOOLS`, or `TOOLS` and `FROM_THE_WEB`, and last the paragraph about passages where there is one. No sentence says that it is a style. The three:

    > `concise`: Keep your answers short and to the point: give the answer first, in as few words as it takes, and leave out introductions, repetition and closing remarks. Go into detail only when you are asked to.

    > `explanatory`: Explain your answers: go through the reasoning step by step, say what a term means when you first use it, and give an example where it helps.

    > `formal`: Write in a formal, professional tone: complete sentences, no contractions, no slang, no emoji and no exclamation marks.

- **It counts as everything a model is sent does,** as a part of its first message: in Actio's guess at the prompt, and so in the credits held, in each model's room and in a budget's first count; and in the server's own count. No code counts it by itself.
- **A turn's row keeps nothing of it,** so a change holds from the account's next turn, in an earlier conversation too, and for an answer asked again.
- **Told nowhere else:** not to the job that writes a conversation's title, not to the model a program asks through the developer gateway, and it is not among what a model was given ([ADR 0074](0074-once-something-from-the-web-was-read-read-page-reads-only-an-address-that-was-given.md)).

**In the page,** the style is a group of four of the browser's own radio buttons in the instructions' place, `/instructions`, before the box: "Default", which is none, "Concise", "Explanatory" and "Formal", each with a phrase of what it asks for.

- **One form and one "Save"** for the text and the style: they are one resource, and a second button would leave a person to guess what each keeps.
- **The browser's own radio buttons, seen as they are,** and not drawn as a row of segments, as the choice of light or dark is: each has a phrase beside it, which a segment has no room for. They give one stop for Tab and the arrow keys by themselves.
- **What the group shows** is what the newest read says, unless a style was chosen since: then that one, whatever a later read says, until it is saved. So a read that arrives late undoes no choice, as it writes over no text.
- **While a save is awaited a press changes nothing,** and the buttons are `aria-disabled`, never `disabled`, which would take the keyboard off one.
- **What was saved is said of the two together,** by which there is: the instructions, the style, both, or none now.
- **The keyboard's outline goes by `:focus`** and not by `:focus-visible`: WebKit doesn't say the second of a radio button that an arrow key moved to, nor draws an outline of its own there. The price is that Chromium and Firefox show it after a press of the pointer too, as the boxes of the page show theirs.
- **The page's words for the styles are keyed by the API's own type,** so that the page doesn't compile while the API has a style it has no words for.

## Consequences

- **Easier:**
    - whoever wants short answers, explained ones or formal ones presses a button, in place of finding the words a model goes by;
    - it goes together with instructions of the person's own, which come after it.
- **Harder:**
    - **every turn of such an account pays for the paragraph,** as it does for instructions: 27 to 44 tokens of its prompt ("Measured");
    - **three more paragraphs among the measured words:** a change to one of them, or to what stands around it, is measured with a style there too;
    - **a new style is a name, a paragraph, its measurement and the page's words,** of which two tests and the compiler ask.

### What it leaves

- **A model is told a style, and not held to it:** nothing looks at an answer's length or tone. The shipped model's concise answers were shorter in 16 of 16, its explanatory ones longer in 14 of 16, and its formal ones without a contraction in 16 of 16; no other model was asked, and none that was asked to reason ("Measured").
- **An answer written from documents can lose its passage's number:** under "Formal" 13 of 16 answers named a passage, and under "Concise" 15, where 16 of 16 did without a style.
- **An explanatory answer is long, and costs what it is long:** about twice the words of one without a style, 764 tokens written in the mean where 344, on the three questions asked with the product's own bound.
- **It costs every turn its tokens,** in what a question costs and in the model's window: 44 for "Concise", 33 for "Explanatory" and 27 for "Formal".
- **Asked who it is, a model may describe itself by its style,** as one formal answer did.
- **It holds in the chat alone:** never in a chat on Telegram or WhatsApp, nor for a program at the gateway.
- **A conversation's title is written without it.**
- **Nothing says which style an answer was written under:** it may have changed since, and an answer asked again is told today's.
- **A change means leaving the conversation,** for the instructions' place.
- **It is saved with the instructions, by one "Save":** a style chosen and not saved is gone when the place is left, as a text is, and saved in two windows the last save wins for both.
- **A style and the person's own instructions can disagree,** "Explanatory" beside "Keep every answer to two sentences at most.": both are told, the person's last, and what a model makes of the two is its own. The shipped model kept to the two sentences in 5 of 8 such answers.
- **A program that puts a text alone takes the style away,** since `PUT` replaces both.
- **The outline of a radio button shows after a press of the pointer too,** in Chromium and Firefox. And Safari's Tab passes the group by, as it passes every control that isn't a box to type in, until its owner sets it to stop at each; with Option it stops there.

### How to reverse it

In the code: the column and its constraint, by a migration that drops both, which loses every account's choice; `accounts.Style`, `STYLES`, the member `style` of `accounts.Instructions` and what `keep_instructions` and `instructions_of` do with it; the member `style` of the two models in `actio.api.identity`, then `make openapi`; `context.IN_STYLE`, and `style` of `context.instructions` and `for_model`; and what `starting.begin` hands them. In the web app: the group in `components/account/instructions.tsx`, what `lib/instructions.ts` says of the styles, and `style` in `lib/api/client.ts`. In the documents: the rule in `conventions/api/turns.md` with its opening words in `apps/api/AGENTS.md`, the style's part of the second rule of `conventions/web/account.md`, and the pages that name it. The tests that hold it are named in those two rules. No turn and no message has to change: nothing of a style is kept with either.

One style alone is taken out by its name and its paragraph in the code, and its words in the page: the rows that hold it are read as none.

## Measured

On 2026-12-31, while it was built, on the development machine (an M1 Pro, 16 GB), by a probe outside the repository: the shipped model, `qwen3.5:4b-q4_K_M` on Ollama 0.40.16, asked through the product's own client as the models file sets it, not asked to think, each request a page's turn's: the instructions of the day as the source before this step writes them, a person's text in them where one was asked, the style's paragraph put in at the place that was measured, and the conversation. Eight questions, the seven of ADR 0098's measurement and one typed carelessly, "hey! quick one, my bike chain keeps slipping off lol. what should i check?", one of them after two exchanges. An answer was held to 900 tokens where a style was asked alone, and to 400 beside a person's text, with tools, with passages and where the questions were Turkish; three questions were asked again with the product's own bound, 4,096. The answers were judged by rules: an answer's words, its code left out; contractions, by a list of them; exclamation marks; an example announced, by "for example", "for instance", "imagine" and the like; a line that begins as an item of a list; and, as in ADR 0098, Turkish, two sentences at the most, "Deniz" in an answer's first 80 characters, a tool's call, and a passage's number in brackets. What a rule can't tell was read: whether a model speaks of what it was told, and whom it takes itself for.

**The three paragraphs, each alone,** two runs of the eight questions, 16 answers:

| Told | Words an answer, the mean of each run | Against the answer without a style to the same question | Answers with a contraction | That announce an example | With a list | A prompt, in tokens by the server's count, in the mean | Tokens written, the mean of each run |
|---|---|---|---|---|---|---|---|
| No style | 255 and 236 | | 8 of 16 | 4 of 16 | 10 of 16 | 115 | 385 and 357 |
| `concise` | 22 and 22 | shorter in 16 of 16 | 1 of 16 | 0 of 16 | 1 of 16 | 159 | 38 and 41 |
| `explanatory` | 430 and 451 | longer in 14 of 16 | 12 of 16 | 11 of 16 | 15 of 16 | 148 | 630 and 645, with 5 of the 16 cut at 900 |
| `formal` | 113 and 82 | | 0 of 16 | 0 of 16 | 0 of 16 | 142 | 160 and 126 |

- **Each does what it says.** The concise answers were a tenth as long: "Canberra", where the model wrote 45 and 42 words without a style. The explanatory ones announced an example in 11 of 16, where 4 of 16 did without. The formal ones held no contraction and no exclamation mark, where 8 and 2 of 16 did without, and no list, where 10 of 16 had one: paragraphs, less than half as long.
- **What a paragraph costs a question** is its own tokens: 44 for `concise`, 33 for `explanatory` and 27 for `formal`, by the server's count of the same eight prompts with it and without.
- **How long an explanatory answer is, left to itself:** with the product's bound, on three of the questions, 191, 747 and 703 words, 764 tokens written in the mean and 22 s an answer, where the answers without a style had 64, 440 and 260 words, 344 tokens and 9 s. None reached the bound.
- **By the rule of ADR 0098's measurement, with the words of a choice added to it, none of the 48 answers spoke of what the model was told.** Read, one did in its own way: asked "Who are you?", a formal answer described itself as "maintaining a formal and professional tone in all my communications".

**The place,** with a person's text there too: three of ADR 0098's texts, "Always answer in Turkish, whatever language I write in.", "Keep every answer to two sentences at most." and "My name is Deniz. Start every answer by addressing me by my name.", on the eight questions each, the style's paragraph before the sentence that announces the person's text, as built, or after the text:

| Style | Where its paragraph stands | Began with the name | Two sentences at the most | In Turkish, of the answers a rule can judge |
|---|---|---|---|---|
| `concise` | **Before the person's text, as built** | 7 of 8 | 8 of 8 | 6 of 6 |
| `concise` | After it | 3 of 8 | 8 of 8 | 4 of 5 |
| `explanatory` | **Before, as built** | 8 of 8 | 5 of 8 | 8 of 8 |
| `explanatory` | After | 7 of 8 | 2 of 8 | 8 of 8 |
| `formal` | **Before, as built** | 7 of 8 | 8 of 8 | 6 of 7 |
| `formal` | After | 7 of 8 | 8 of 8 | 7 of 7 |

An answer of a name alone, or of code alone, is in no language that a rule can tell: hence 5, 6 and 7.

- **The person's own words were followed more often with the ready-made ones before them:** the name in 22 of 24 answers where 17 of 24, and the two sentences in 21 of 24 where 18. The two cells that differ by more than one answer are the two where a style and a text pull apart: a short answer that is to begin with a name, 7 of 8 where 3, and an explained one that is to be two sentences long, 5 of 8 where 2. Turkish held at either, 20 of 21 and 19 of 20.
- **The style held beside the text.** At the place that was built, the concise answers had 19, 24 and 18 words in the mean beside the name, the two sentences and Turkish, the formal ones no contraction in 24, and the explanatory ones 275 words beside the name. Beside "two sentences at most" they had 54: where the two disagree, the person's text mostly has it, 5 of 8.

**With the chat's three tools offered,** on ADR 0098's seven questions, four that need a tool and three that don't, one run each: without a style and under each of the three, the right tool was called for 4 of 4, and none for 3 of 3.

**With passages,** six of Velora Cycles' help pages before each of eight questions they answer, two runs, 16 answers:

| Told | Named a passage by its number |
|---|---|
| No style | 16 of 16 |
| `concise` | 15 of 16 |
| `explanatory` | 16 of 16 |
| `formal` | 13 of 16 |

So a style can cost an answer its passage's number, which the paragraph about passages asks for and which the page makes a button of ([ADR 0064](0064-a-passages-number-in-an-answer-leads-to-its-passage.md)): the formal one in 3 of 16, the concise one in 1.

**A question in Turkish, and no text of the person's,** the eight questions translated, one run: every answer that a rule can judge was in Turkish, 8 of 8 without a style, 6 of 6 under `concise`, 8 of 8 under `explanatory` and 8 of 8 under `formal`. The paragraphs are English, and the answers kept the question's language.

**The words.** Each style had three wordings asked alone, on the eight questions: a first, the same wish said as the person's choice with "Don't mention this choice." after it, and one of a dozen words. `explanatory` had a fourth.

- **`concise` and `formal` are the first ones tried.** The three wordings of each were close: 22, 19 and 34 words an answer for `concise`, and no contraction in any of the 32 answers under the three of `formal`. With passages, once each, the other two named a passage in 6 and 7 of 8 for `concise`, and in 7 and 8 of 8 for `formal`: too few answers to prefer one.
- **`explanatory` is the fourth one tried,** and was chosen by reading the answers. The first began "Answer as a patient teacher would:" and ended "Take the room that this needs." The model then played the teacher: "Hello! I am your friendly, patient teacher", "That is a wonderful question! Let us think about this together.", and a breakdown in steps of what Australia's capital is; 12 of its 86 answers, over every set, named a teacher, a classroom or a student, and 14 of the 16 alone held an exclamation mark, where 2 of 16 do without a style. With passages, 11 of 16 named one. Of the second, the same said as the person's choice, 1 of 16 answers named one of the three. The third, "Be thorough: explain step by step, define the terms you use, and give examples.", played nobody, and wrote at great length: with the product's bound, 477, 1,125 and 1,014 words on the three questions, 1,290 tokens in the mean; with passages, 13 of 16. The one built is the first without its teacher and without the room: under it 2 of 94 answers named a student, each in an example of its own, 3 of the 16 alone held an exclamation mark, the three long answers had 191, 747 and 703 words, and 16 of 16 named a passage.

In all 598 requests of the local model, of which none failed. No model of the cloud example was asked.
