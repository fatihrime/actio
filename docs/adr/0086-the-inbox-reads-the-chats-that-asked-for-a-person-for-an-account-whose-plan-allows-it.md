# 0086. The inbox reads the chats that asked for a person, for an account whose plan allows it

- **Status:** accepted
- **Date:** 2026-12-22

## Context

A chat on one of the installation's channels that asks for a person is recognised by rules, answered that nobody can take it over, and keeps when it first asked ([ADR 0082](0082-a-chat-that-asks-for-a-person-is-recognised-by-rules-and-told-that-none-can-take-it-over.md)). Nothing read that time, and nothing else was kept: the message that asked lost its text once it was settled, since no question holds it. So nobody of the installation could find such a chat, or know what it wanted.

The inbox is where a person of the installation takes such a chat over. It comes in four steps, and this record is the first, the reading: which chats asked, and what was said in one of them. Taking a chat over, answering in it and handing it back, the inbox's page, and what the bot and its model say of a person come after it, each with a decision of its own.

What the choice had to fit:

- **What the inbox shows is what strangers wrote,** each to a chat they take for their own: who may read it has to be said by whoever runs the installation, and never be what an account has by itself.
- **There is one thing that says what an account may:** its plan, read with its session at every request, and changed by `actio plan` from the account's next one ([ADR 0020](0020-usage-limits-on-turns.md), revision "an account has a plan of its own"). A plan's `api_keys` is asked so ([ADR 0033](0033-api-keys-kept-as-their-hashes.md)).
- **A chat is a guest of its own** ([ADR 0077](0077-a-telegram-chat-is-a-guest-whose-messages-are-fetched-by-the-apis-process.md)): its conversations are that guest's, and all of it goes 30 days after its last message.
- **What a chat's model is told was measured** ([ADR 0081](0081-a-channels-model-is-told-whom-it-answers-for-and-of-its-passages-in-a-chats-words.md)), its history among it: a request for a person and Actio's sentence are in neither.
- **On WhatsApp a chat's id is the person's phone number** ([ADR 0083](0083-a-whatsapp-chat-is-a-guest-whose-messages-meta-delivers-to-a-webhook.md)).

## Options considered

1. **Who may read:**
    1. **An account whose plan says so,** a key of the plans file, `inbox` (chosen).
        - Pro: the one place that says what an account may goes on being one, with the command that is there, `make plan`, and a change holds from the next request.
        - Con: an account is on one plan, so who answers chats and makes API keys too needs a plan that gives both.
    2. **A setting that lists the addresses of the accounts that may.**
        - Con: a second place that says who may what; a restart for each change; and an address in the settings of an account that may be gone.
    3. **A column on the account's row, with a command of its own.**
        - Con: a third place, with a migration and a command, for one yes or no.
2. **Where the text of a request is kept:**
    1. **In a table of its own, a line of its chat** (chosen).
    2. **On `channel_messages`, no longer emptied when a request is settled.**
        - Con: a settled row would need a second reason to hold a text, against the check that says none does; and what a person of the installation answers, which the next step adds, is no message of the chat's.
    3. **As messages of the chat's conversation,** the request and Actio's sentence.
        - Con: both would stand in what the model is shown at the chat's next question, which changes measured words; and a message without a turn is new to `actio.chat`.
3. **Which chats are listed:**
    1. **Those that asked for a person** (chosen).
    2. **Every chat of the channels.**
        - Con: whoever has the plan would read every stranger who wrote to the bot, most of whom asked for nobody.

## Decision

**An account whose plan has `inbox = true` reads, through two routes, the chats of the installation's channels that asked for a person, the one that asked first before the others, and what was said in one of them. A request for a person is kept from now on, whole, as a line of its chat. Nothing is taken over and nothing is sent: the bot answers as before, and says what it said.**

- **A plan's `inbox`,** `true` or `false` as TOML writes them and nothing else, `false` where it is left out, as `api_keys` left out gives none. `actio.api.dependencies.inbox_allowed` asks it through `Plans.plan_for`, at every request, and never of a guest, whatever the guests' plan says. The routes take `InboxReader`, which takes the session as every route does, 401 without one, and then refuses: a guest, 403, "A guest can't open the inbox. Sign up first, with POST /api/account."; an account whose plan has none, 403, `Your plan, "Free", doesn't include the inbox.`
- **In the shipped plans file `dev` alone has it.** Whoever runs an installation alone has one account, and an account is on one plan: on a plan of its own for the inbox, that account would lose its API keys while it looks at it. Where other people answer the chats, they are given a plan of their own, with `inbox = true` and no `api_keys`. The file says what the key opens: every chat that asked, whoever's it is.
- **A chat's lines,** `channel_lines` (migration 0030): the id of the message each was, so that one kept twice is one row; its chat, with which it goes; its text, whole; and when it was taken in. `inbox.person_asked` keeps them in the unit of work that sets the chat's mark, one for each message of the burst ([ADR 0085](0085-several-messages-a-chat-sends-in-a-burst-are-answered-as-one.md)), and a request answered again, after a crash or a send that failed, keeps none twice. The message itself is settled as before, and holds no text then. A question, a command and a message that can't be read keep no line. Every line is a person's today, so no column says who wrote it.
- **The reading,** `actio.channels.handover`, two functions that change nothing, read no clock and say nothing in the log:
    - **the chats that asked** (`asked_chats`), on every channel and with every account of the installation's there, by when they first asked and then by their id: each its id, its channel, that time, and the first 200 characters of its earliest line, or nothing for a chat that asked before this record. One statement for all of them, which cuts the texts itself, since a WhatsApp text may have 2,000,000 characters;
    - **what was said in one** (`lines_of`): every message of every conversation of the chat's guest, those `/new` let go of among them, a question as the person's and an answer as the assistant's, by its text alone, joined as it was sent, never its reasoning; and the chat's kept lines. In the order of their time: a question's and a kept line's when its message was taken in, a question of several messages when the first of them was, and an answer's when it ended. A question's turn begins later than it was sent, by the wait for its chat to fall quiet at the least ([ADR 0085](0085-several-messages-a-chat-sends-in-a-burst-are-answered-as-one.md)): dated by its turn, a request for a person sent a second after a question stood before it, so a question is dated by the row of the chat's messages that has its id. Of one moment, a kept line first, then a question, then an answer, then by id. The newest 200, and whether there are earlier ones. A message without words is no line, and is left out by the statement that reads the messages, so that it takes the place of none that has some. The messages are one statement's and the kept lines another's, and nothing is compared across the two, so nothing is held still for them.
- **The routes,** `actio.api.inbox`:
    - `GET /api/inbox`: the chats that asked, 100 at the most, and whether there are more;
    - `GET /api/inbox/{chat_id}`: one of them, with its lines, and whether there are earlier ones. An id no chat has and one of a chat that never asked are the same 404, "No chat with this id has asked for a person.": the plan gives the chats that asked, and no other.

    Neither says the chat's id on its channel, a person's name, or the installation's account on the channel. Neither counts against a limit of its own: a route that refuses whoever has no session, or not the plan, is not one that anyone can call. When a chat is read, one line at `info` says which account read which chat, by Actio's own ids; no line says a text.

- **The sentences of ADR 0082 stay,** to the character: nobody can take a chat over yet, so they are true. The mark stays too, and nothing clears it: the next step will, when a person hands a chat back.

## Consequences

- **Easier:**
    - whoever runs the installation finds the chats that asked for a person, since when, and what for, without reading the database;
    - the taking over has what it needs: the chats, their lines, a table a person's answers can be kept in, and who may.
- **Harder:**
    - a request's text is kept where it was let go of before, for as long as its chat;
    - an account on `dev` reads what strangers wrote to the installation's channels: it was given to accounts that make API keys, and gives more now. An installation that put an account on it for its keys alone takes `inbox` out of that plan, or puts the account on one without it.

### What it leaves

- **nothing is taken over yet,** and the sentence still says that nobody can;
- **the inbox has no page:** two routes, for a program or a shell with an account's session;
- **only the chats that asked are listed:** one whose request the rules don't know isn't there;
- **no paging:** past 100 chats, and past a chat's newest 200 lines, the answer says that there are more, and nothing gives them. Nothing takes a chat off the list yet but its end, so once 100 chats have asked, one that asks later isn't listed until earlier ones are gone;
- **Actio's own sentences in a chat aren't lines:** the answer to a request, a refusal, the greeting. A chat's lines show the request, and not what it was answered;
- **a question refused before its turn began** left no message, as one sent too fast or past a usage limit, and is no line;
- **the lines say what was recorded, not what arrived:** an answer that a stop of the process cut short, which the chat was never sent, stands before the one its question was given next, and so does one the channel refused;
- **a request's text is kept for as long as the chat,** 30 days after its last message;
- **a chat's id on its channel isn't shown,** so two chats are told apart by their channel, their time and their words;
- **reading a chat is one line in the log, and listing them is none.**

### How to reverse it

Take `inbox` out of the plans file, and nobody opens the inbox: both routes answer 403. In the code: `actio.api.inbox` and its line in `actio.app`, `actio.channels.handover`, `InboxReader` and what stands beside it in `actio.api.dependencies`, `inbox` of `PlanEntry` and `Plan` with its lines in the two plans files, then `make openapi`; the lines that `inbox.person_asked` keeps, `ChannelLine`, and migration 0030 down, which drops what each request said and keeps the chats and when each asked; the rule in `conventions/api/channels.md` with its opening words in `apps/api/AGENTS.md`; the lines in the two guides and on the page of known limitations; and the tests that hold them.

## Measured

On 2026-12-22, on an M1 Pro with 16 GB, on a throwaway Postgres 17 as the tests start one, each read 20 times in a row by the two functions, with made-up rows, in two runs:

- **the list:** 100 chats of the 2,000 that had asked, among 20,000, about one text in a hundred of 2,000,000 characters: 5.1 and 6.9 ms in the middle of the 20, 37 ms the slowest. No index was added for it;
- **one chat:** its newest 200 lines of 4,000 messages, each answer some 2,000 characters with as many of reasoning, and each question with its row of the chat's messages, which dates it: 27 and 24 ms in the middle, 41 ms the slowest.

## Revisions

### 2026-12-22: a chat is taken over, and a line says who wrote it

Since [ADR 0087](0087-a-chat-that-asked-for-a-person-is-taken-over-by-an-account-of-the-inbox-which-answers-in-it-and-hands-it-back.md), the inbox's second step, the inbox no longer only reads: an account that may open it takes a chat over, answers in it, and any such account hands it back, by three routes more. The plan's one key, `inbox`, gives that too. What no longer holds here:

- **"Every line is a person's today, so no column says who wrote it":** a line says so, `channel_lines.by`, the `person` or the installation's `staff` (migration 0031). Beside the requests, the lines hold what a chat wrote while it was taken over, a question and a command among it, and what it was answered then. Of one moment, a line of the staff's stands after an answer;
- **"the first 200 characters of its earliest line":** the list shows the chat's first request since it was last handed back, the earliest of the person's lines since the chat's mark, which a hand-back empties and the next request sets anew. An earlier line would be of a request that was dealt with;
- **"nothing clears it"** and "Nothing takes a chat off the list yet but its end": a hand-back does both;
- **"nothing is taken over yet" and "two routes",** under "What it leaves": a chat is, and there are five.

Both reads say since when a chat is taken, and whether it is by the account that asks, and never by which other. The rest of this record stands, the bot's sentence that nobody can take a chat over among it, until a later step changes it.

### 2026-12-22: the inbox has a page

Since [ADR 0088](0088-the-inbox-has-a-page-that-is-read-again-every-five-seconds-and-shows-what-was-written-as-plain-text.md), the inbox's third step, an account opens it at `/inbox`: "the inbox has no page", under "What it leaves", no longer holds. Both routes are as they were. The page reads the open one again every five seconds, so "Reading a chat is one line in the log" is twelve a minute there for each chat somebody has open.

`GET /api/usage` says whether whoever asks may open the inbox, `inbox`, by the function this record gave the question to, `inbox_allowed`: the page shows its link by that, and the gate stays the routes' own.
