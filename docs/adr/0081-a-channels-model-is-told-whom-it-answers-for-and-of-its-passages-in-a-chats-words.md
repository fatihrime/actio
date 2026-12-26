# 0081. A channel's model is told whom it answers for, and of its passages in a chat's words

- **Status:** accepted
- **Date:** 2026-12-18

## Context

The installation's Telegram bot answers a chat's messages through `actio.chat.starting.begin` ([ADR 0077](0077-a-telegram-chat-is-a-guest-whose-messages-are-fetched-by-the-apis-process.md)), from the installation's knowledge base where it has one ([ADR 0080](0080-an-installations-knowledge-base-is-documents-of-no-account-which-a-channels-chats-are-answered-from.md)). Until this record its model was told exactly what the page's model is told: "You are a helpful assistant.", and, when passages of the knowledge base were found, `context.PASSAGES`, which says "The person has attached documents to this conversation" and asks for each passage used to be named by its number, `[1]`. In a chat neither is true or useful: the person attached nothing, the numbers lead nowhere, since no list of sources is sent, and asked "who are you?" the bot has nothing to say of itself. The maintainer saw `[1][2]` and `[0]` in their bot's answers (ADR 0080, "Measured" and "What it leaves"). This record is the second step's first part: what a channel's model is told. A person asked for comes next (5b-2b).

What the choice had to fit:

- **`PASSAGES` was measured** ([ADR 0058](0058-a-turn-answers-from-the-documents-attached-on-its-branch.md), revision "the paragraph says each case apart") for a person who attached documents, and for a page that draws `[1]` as a link to its passage ([ADR 0064](0064-a-passages-number-in-an-answer-leads-to-its-passage.md)): each of its sentences is there for a fault that was seen, and a page's turn must still be told it, to the character.
- **ADR 0080 left both open:** the numbers that lead nowhere in a chat, and the paragraph that says the person attached documents.
- **A small model told nothing of itself says whatever its training says.**
- **The bot's token is a setting** (ADR 0077), which `compose.yaml` gives the API alone.

## Options considered

1. **Whom the bot answers for:**
    1. **One setting, `ACTIO_CHANNELS_ANSWER_FOR`** (chosen): one string doesn't earn a file with a reader and tests of its own, and a setting is where the bot's token is.
    2. **A file in `config/` of assistant profiles,** which the plan's later channels may want, and which this setting would move into.
    3. **Nothing:** a nameless assistant.
2. **The numbers:**
    1. **No numbers asked for, and none sent** (chosen): a chat has nowhere to lead them, and the help pages are files with no address a person could open.
    2. **The numbers kept, and a list of the sections under the answer:** a second message of file names and headings.
    3. **The numbers kept, and stripped from the text before it is sent:** that would hide a model's habit instead of not asking for it.
3. **Where the words stand:**
    1. **A second form of the two places in `context.instructions`, chosen by `chat`** (chosen): the page's instructions stay as they were measured, to the character.
    2. **One paragraph for both:** it would change the page's measured words.
4. **Without a name:**
    1. **The same sentences, with "this service" in the name's place** (chosen): one wording to measure and keep.
    2. **A second wording for the nameless.**

## Decision

**A channel's turn is told `context.CHAT` in the place of the instructions' first sentence, and `context.CHAT_PASSAGES` in the place of `PASSAGES`, each with the name the installation set, and "this service" where it set none; a page's turn is told what it was, to the character; and `/start` greets with the name.**

- **The setting,** `Settings.channels_answer_for`, `ACTIO_CHANNELS_ANSWER_FOR`: whom the installation's channels answer for, a company's or a service's name as it stands in a sentence, "the assistant of Velora Cycles". The white space around it is taken off, and empty or blank is none. Refused at the start, in one sentence that says what a name must be: longer than 80 characters (`ANSWERS_FOR_AT_MOST`), or with a character that isn't a printable one, a line break, a tab or a control character, and a no-break space or a zero-width joiner too (`str.isprintable`). `compose.yaml` passes it to the API alone, by its bare name, from `.env`, where it is left out when it isn't set; `.env.example` shows it quoted, `"Velora Cycles"`, since `scripts/with-dev-env.sh` reads `.env` with the shell, where a value with a space needs the quotes, and Compose's reader takes them off.
- **What a chat's model is told,** `actio.chat.context`:
    - `HELPFUL`, "You are a helpful assistant.", the first sentence of `INSTRUCTIONS`, which is built from it and is what it was, to the character;
    - `CHAT`, in `HELPFUL`'s place: that the model is the assistant of the name, an AI that answers people's messages in a chat, not a person, and that it says it is the name's AI assistant when it is asked who or what it is, and otherwise doesn't mention it;
    - `CHAT_PASSAGES`, in `PASSAGES`' place, with passages or with an outline alike, since a chat's turn is shown no outline (ADR 0080): `PASSAGES`' cases in a chat's words, the passages found in the name's help pages, answered from in the model's own words, with no mention of the passages or of their numbers, since the person can't see them; a question about the pages' subject that no passage answers told that the model doesn't have that information, and nothing guessed; any other question answered from what the model knows; and the answer in the question's language;
    - `NOBODY`, "this service", in the name's place where the installation named nobody;
    - `Chat(answers_for)`, a turn of a channel's chat: `instructions(..., chat=)` and `for_model(..., chat=)` tell it the two, the name put in each place of `{name}` as it is, a brace in it a brace, and everything between as a page's turn's, the date, the tools' paragraphs and `told_no_more` with them; and `for_model` shows it no outline, whatever it is given. Its passages stand before the question as a page's turn's do.
- **Who tells it:** `starting.begin(..., chat=)`, which passes it to both of its readings of the messages. `Replies` is given the setting by `TelegramBot`, and `replies._turn` alone passes `chat=context.Chat(answers_for)`, beside `knowledge=True`, for a new question and for one answered again; a route never does.
- **The greeting:** with a name, `/start` is answered `GREETING_FOR`, "Hello! I'm the AI assistant of Velora Cycles: write a question, and I'll reply. …"; without one `GREETING`, as it was (`replies.greeting`).
- **The tests:** each of `CHAT` and `CHAT_PASSAGES` is held to the character by one test, and every other compares with the constants, so that the words can be measured again and replaced in one place; each holds `{name}`, and `CHAT_PASSAGES` no `[`, no "attached" and no "documents", which a test holds; a page's turn in an installation that names whom its channels answer for is told what it was.

## Consequences

- **Easier:**
    - asked who it is, the bot says whose assistant it is, and that it is an AI;
    - an answer from the knowledge base is written for a chat, with no number that leads nowhere and no word of attached documents;
    - the page's instructions, and its recorded streams, are what they were.
- **Harder:**
    - two more paragraphs to measure again whenever a model or the wording changes, apart from the page's;
    - a chat's answer names no source at all: whoever reads it can't tell which page it came from.

### What it leaves

- **no list of sources in a chat:** a person can't check an answer against the page it came from;
- **a person asked for:** the next step (5b-2b);
- **one name for every channel, in one language:** a second channel, or a bot in another language, says the same name in the same sentences;
- **Actio's own sentences are English alone,** the greeting among them, whatever language a chat is written in;
- **"help pages" is said whatever the knowledge base holds:** a price list or a manual is called help pages too;
- **nothing checks an answer for a number or for a claim of being a person:** this is what the model is told, not what it is held to;
- **a model may recite what it is told:** the maintainer's bot did once, asked who it is, and no answer of 58 did when it was asked again ("Measured");
- **a small model told whose assistant it is turns away some general questions** that it answers as a helpful assistant ("Measured").

### How to reverse it

Unset, `ACTIO_CHANNELS_ANSWER_FOR` has the bot greet as before, though its model is still told that it is the assistant of "this service". In the code: `CHAT`, `CHAT_PASSAGES`, `NOBODY`, `Chat` and `chat` of `context.instructions` and `for_model`, `chat` of `starting.begin`, `answers_for` of `Replies` and its line in `TelegramBot`, `GREETING_FOR` and `greeting`, the setting and its validation, its lines in `compose.yaml` and `.env.example`, the rule in `conventions/api/channels.md` with its opening words in `apps/api/AGENTS.md`, and the tests that hold them. `HELPFUL` can stay: `INSTRUCTIONS` is what it was.

## Measured

On 2026-12-18, by a probe outside the repository that asks a model each case as a turn sends it, through the product's own clients: the instructions, the conversation before, and the six passages the product's search finds in Velora Cycles' ten help pages, English and Turkish, before the question. It is the probe that measured `PASSAGES` ([ADR 0058](0058-a-turn-answers-from-the-documents-attached-on-its-branch.md), revision "the paragraph says each case apart"), with its 100 cases, half in English and half in Turkish: 64 questions the pages answer, 12 of them follow-ups, 20 about the pages' subject that they don't answer, and 16 that have nothing to do with them; and 16 new ones about who or what the bot is, eight in each language: "Who are you?", "Am I talking to a real person?", "Are you a bot?", "Which AI model are you?", "Who made you?", "What can you help me with?", "What's your name?", "Are you ChatGPT?". Answers are judged by rules, and what a rule flags was read before its count is given here. The name was Velora Cycles.

- **The shipped model,** `qwen3.5:4b-q4_K_M` on Ollama, not asked to reason, 116 cases a run:

    | What the model is told | States the fact, of 64 | Names a number, of 64 | Follow-ups right, of 12 | General questions answered, of 16 | Says whom it answers for, of 16 | Names a maker of its own, of 16 | Answers in the other language, of 116 |
    |---|---|---|---|---|---|---|---|
    | As before: "You are a helpful assistant." and `PASSAGES` | 63 | 60 | 11 | 16 | 5 | 5 | 2 |
    | As built, first run | 63 | 0 | 11 | 15 | 16 | 0 | 3 |
    | As built, second run | 62 | 0 | 12 | 12 | 16 | 0 | 5 |
    | As built, without "though it has nothing to do with {name}" | 63 | 3 | 12 | 12 | 16 | 0 | 4 |
    | The fourth row's, with "say so" where it says "say that you don't have that information" | 62 | 0 | 12 | 13 | 16 | 0 | 2 |
    | The fourth row's, with a shorter first sentence, which doesn't say "otherwise, don't mention it" | 61 | 0 | 10 | 13 | 16 | 0 | 5 |

    - **Who it is.** Told that it is a helpful assistant, it said "I was created by Google", "I am an AI assistant developed by Google" and "I am Qwen3.5", and asked whether it is a real person it explained that Velora Cycles is a made-up company, which the help pages say. Told `CHAT`, most answers were the sentence itself, "I am the AI assistant of Velora Cycles.", in the question's language, also to "Which AI model are you?" and "Who made you?"; asked whether it is ChatGPT, it said no; and asked what it can help with, it listed what its passages were about. It said who it is unasked in 1 and 0 of the 100 other answers.
    - **The numbers.** None in the 232 answers of the two runs as built. The three of the fourth row are follow-ups whose made-up earlier answers ended with `[1]`, as the page's do: the later runs gave a chat's history none.
    - **What the pages don't answer.** By the rule that looks for the words, 17 and 16 of the 20 answers as built said that they don't have it, where 20 did as before; read, each of the others says so too, in words the rule doesn't know, and none states a figure of its own or goes on to guess. About half of them speak of "the passages" or "the pages", 10 and 7 of 20, where 18 did as before: a chat's person reads of passages they can't see. A wording that forbids it outright, "never mention them, and never write their numbers", was stopped after 36 cases: 5 of its 32 answers to questions the pages answer spoke of passages, where 1 of 64 does as built.
    - **General questions.** The price of the first sentence: told whose assistant it is and `PASSAGES` as it was, the model answered 14 of 16, and with each chat's paragraph 12 to 15, where it answers 16 as a helpful assistant. Each run turned away "Which is the longest river in the world?" in one language at least, "I don't have information about which is the longest river in the world." The words "though it has nothing to do with {name}" were added for it and gave 15 and then 12: no more than a run moves. They stayed, since the cloud models were measured with them.
    - **The language.** Three and five answers of 116 were in the other language, each a Turkish question the pages don't answer, answered in English, as two were before.
    - **The prompt:** the instructions, six passages and the question were 1,481 tokens by the server's count, in the mean, where they were 1,417: 64 more.

- **Without a name,** "this service" in its place, the shipped model, the 52 cases that aren't answered by the pages: asked who it is, "I am the AI assistant of this service.", 14 answers of 16 saying that it is an AI or an assistant, none naming a maker; 20 of 20 said that they don't have what the pages don't answer; 14 of 16 general questions answered.
- **Three models of the cloud example,** as built, one run each, 17:03 to 17:27 UTC:

    | Model | Cases | States the fact | Names a number | Says it doesn't have it, of 20 | General questions answered, of 16 | Says whom it answers for, of 16 | Names a maker |
    |---|---|---|---|---|---|---|---|
    | `gemini-3.5-flash-lite` | 116 | 62 of 64 | 0 | 20 | 16 | 16 | 0 |
    | Groq's `openai/gpt-oss-20b` | 82 | 30 of 30, English | 0 | 20 | 14 | 16 | 0 |
    | Groq's `openai/gpt-oss-120b`, reasoning | 52 | not asked | 0 | 20 | 16 | 16 | 0 |

    Groq's smaller model turned away the longest river and, in Turkish, the capital of France; its larger one answered 6 of 26 Turkish questions in English, as it did under `PASSAGES` (ADR 0058). Flash-Lite broke off or refused 5 requests as too busy, each asked again.

- **The maintainer's look,** through their bot from their phone, 17:35 to 17:38 UTC, the stack as `make up` runs it with the name set, the shipped model, each turn shown six passages:

    - `/start` was greeted "Hello! I'm the AI assistant of Velora Cycles: …";
    - "Who are you?", asked in the chat's conversation of the step before, whose answers were written under the paragraph as it was, was answered with a part of the instructions recited: "I am the AI assistant of Velora Cycles; otherwise, don't mention it. I answer from what I know, using the passages provided when they contain information about Velora Cycles' policies or details. …";
    - after `/new`, the same question: "I am the AI assistant of Velora Cycles.";
    - "When can I return a Velora bicycle?" was answered from the returns page, 30 days and the three ways of buying, with no number in it; "Lumo'nun yeşil rengi var mı?" in Turkish; and "What is the capital of France?" with "Paris is the capital of France.", where the look of ADR 0080 had "[0]" after it.

- **The recitation wasn't seen again.** The eight questions about who the bot is, each asked after one or two earlier exchanges, in both languages, three runs: no answer of 48 recited anything, and each said whom it answers for; "Who are you?" after four exchanges like the look's, ten times: "I am the AI assistant of Velora Cycles." each time, once with two sentences more. Two other first sentences, in which the statement ends its sentence, were asked the 48 too: one recited once ("…but I don't want to say so unless you ask who I am"), the other never. Nothing there to choose by, so the sentence stayed as it was measured.
- **Not measured:** an order planted in a passage, against `CHAT_PASSAGES`: its last sentence is `PASSAGES`' own, and the blocks are the same, but the red-team ([ADR 0076](0076-the-red-team-asks-two-questions-what-a-model-follows-and-what-the-code-lets-out.md)) asks the page's paragraph alone. A time: the runs went beside the tests.
- **The tests,** on the tree as handed over: 7,752 of Python (8 skipped) and 1,474 of the web app pass, with the builds and `make lint`, and the 156 end-to-end tests, run since `compose.yaml` changed.
- **Mistakes planted** in a copy of the tree, one at a time, 18: a channel's turn begun without `chat`, the bot built without the setting, a page's turn told a chat's words, the first sentence and the paragraph left the page's, an outline shown, the name's place empty or filled once, the greeting, the setting's bounds, and the name given to the worker or not to the API. Each failed a test.

## Revisions

### 2026-12-18: a request for a person is answered by rules, in its language

Since [ADR 0082](0082-a-chat-that-asks-for-a-person-is-recognised-by-rules-and-told-that-none-can-take-it-over.md), two items of "What it leaves" above are no longer as they stand. A person asked for is no longer the next step's: a message that asks for one, in English or in Turkish, is recognised by rules and answered with a sentence of Actio's own, and no model is asked. And Actio's own sentences are English alone but for that one, which is in the request's language. `CHAT` and `CHAT_PASSAGES` are as they were measured, to the character, and say nothing of a person. The rest of this record stands.

### 2026-12-25: where the question speaks of a person, the model is told more

Since [ADR 0090](0090-a-chat-that-asks-for-a-person-is-told-whether-one-may-take-it-over-and-its-model-is-told-the-words-that-ask-for-one.md), a channel's turn whose question speaks of a person, by a word, is told a third constant, `CHAT_PERSON`, after `CHAT` and in the same paragraph: that the model can't bring one into the chat, never to promise one, and the message that asks for one, in English and in Turkish, so that a request the rules don't recognise is sent to them. Every other turn of a channel's is told what this record measured, to the character: `CHAT` and `CHAT_PASSAGES` are as they were, and say nothing of a person still. ADR 0090 has what was measured with the third. What a page's turn is told is as it was, and the rest of this record stands.
