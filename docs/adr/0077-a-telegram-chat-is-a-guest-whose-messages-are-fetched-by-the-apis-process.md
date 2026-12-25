# 0077. A Telegram chat is a guest whose messages are fetched by the API's process

- **Status:** accepted
- **Date:** 2026-12-17

## Context

Phase 5 brings the chat to other services' chats, the channels: first an assistant on Telegram, then a support bot on WhatsApp. This record is the first: an installation with a Telegram bot's token answers the private text messages its bot is sent, each a question of a conversation, answered by the models file's default model as a question in the page is, under the same limits, and the answer sent back as a message.

What the choice had to fit:

- **A message has to become a turn by the very order a question in the page does:** the models' chain, the plan's answers at once, the room, the budgets, the breakers, the credits. Since this step's first part that order is written once, below the routes ([ADR 0022](0022-turns-that-run-apart-from-their-request.md), revision of 2026-12-17).
- **The gate in front of a model's server is one a process** ([ADR 0023](0023-answers-that-wait-their-turn.md)), and so is the runner that halts the answers being written at a stop: a process that answers beside the API's would ask the same server past its gate.
- **Telegram gives a bot two ways to have its messages:** a long poll, which a program asks, or a webhook, an address of the installation's that Telegram calls. Many installations run on a laptop, behind a router, with no address anyone can reach.
- **Telegram keeps a message nobody confirmed for 24 hours**, and has no key against a message sent twice.
- **The token is in the address of every call**, and whoever has it is the bot.
- **Who writes to a bot is anyone who finds it:** there is no account of the installation's behind a Telegram chat, and nobody logs in.
- **WhatsApp comes next,** on the same tables.

## Options considered

1. **How the messages come:**
    1. **A long poll** (chosen): works behind any router, and asks nothing of the installation's reachability. One program may poll a token at a time.
    2. **A webhook:** an address Telegram can reach, with TLS, which a laptop hasn't got. Later, maybe, for an installation that has one.
2. **Where the bot runs:**
    1. **In the API's process,** a task of its lifespan (chosen): its turns pass the API's gates, and its runner halts them at a stop.
    2. **In the worker:** the worker has a gate of its own, which the API's doesn't know of, and runs one job at a time.
    3. **A process of its own:** a third gate, and a third container to keep.
3. **Who a chat is:**
    1. **A guest of its own** (chosen): on the guests' plan, with its own limits, made with the chat's first message and kept 30 days after its last, then deleted by the guests' sweep that exists, with everything it has.
    2. **One account for every chat:** one plan's limits shared by everyone who writes, and one person could spend them all.
    3. **Linking a chat to an account of the page:** a person who has one would keep their plan; later, beside this.
4. **What a message is between Telegram and the answer:**
    1. **Stored before it is confirmed** (chosen): each update kept in its own transaction, and confirmed by the next poll; answered from the table, settled only once its answer was sent. Nothing is lost by a restart, and a message delivered twice is one row, never asked twice.
    2. **Answered from memory:** a restart in the middle loses what was confirmed and not answered.

## Decision

**A private message to the installation's Telegram bot is taken in, stored, and only then confirmed; each chat is a guest of its own; and the API's process, where the token is set, polls the bot's messages and answers each chat's waiting messages one at a time, as questions begun by the one order a turn has.**

- **Where:** `actio.channels`, a layer of its own between `tables` and `chat`, which knows no web framework and reads no clock: `models`, the tables; `inbox`, taking a message in; `replies`, answering a chat's waiting messages; and `telegram`, Telegram's own, its Bot API's client, how its updates are fetched and read and how a text is sent. All but `telegram` know nothing of Telegram's form, for WhatsApp.
- **The tables,** one migration (0026): `channel_chats`, a chat by its channel, the installation's account there, the bot's id, the part of its token before the colon, and its id there, with the guest it is and the conversation its next question goes to; `channel_messages`, each message as it came, with the database's own count of its arrival, its kind, `text` or `unreadable`, and its text until it is settled. A message's id is its question's too, so that one asked already is never asked again.
- **The client** asks through a transport alone, never through `httpx2`'s client, which writes a request's address in the log: the token is in it. Every failure is a kind, whose text is the kind alone, with nothing chained to it. It is the one module of the channels that imports the HTTP client.
- **Taking in:** each update, in order, in one transaction: the chat found or made, its guest kept for 30 days from that message, the message inserted once. The next poll confirms it by its offset. Postgres or Valkey away: the message is tried again after a pause that grows, and neither it nor what is behind it is confirmed. Passed over, and confirmed: anything that isn't a message in a private chat from a person, and a message that breaks on an error of Actio's own, which would break each time and hold up everyone behind it. A new chat counts against the new guests' limit, under the channel's name; past it nothing is kept, and the person is told once.
- **The guest and the sweep:** a message's keeping of its guest is one `UPDATE` of the guest's row, which waits for a sweep that holds it and then finds it gone, when the chat is made anew; a sweep that comes while it holds the row skips it.
- **Answering:** one message at a time in a chat, in their order, different chats beside each other. `/start` greets, `/new` lets go of the conversation, neither asks a model. A question is counted against its guest's pace, the page's, begun through `actio.chat.starting` with the default model, no thinking, no tools and no title, and run in the app's runner. Its answer is the text of what was recorded, cut into parts of 4,096 UTF-16 code units at the most, each sent with no preview of its links: Telegram's servers would fetch the first address of a message the moment it is sent, so a link a model wrote could carry something out with nobody clicking it ([ADR 0074](0074-once-something-from-the-web-was-read-read-page-reads-only-an-address-that-was-given.md)'s reasoning). A refusal is the sentence the page shows. The message is settled once the last part was sent.
- **After a stop or a crash:** a turn interrupted by a stop sends nothing, and its message waits; at the next start a message asked already is answered from its record, asked once more when its turn was interrupted.
- **Failures:** Telegram told to wait is waited for; a send that fails for now is tried again a few times, then at the chat's next message, once Telegram is reached again, or at the next start; a refused one, a blocked bot's, settles the message with a line. A poll that fails is asked again after a pause that grows to a minute; another program's poll is said once, and asked again every 30 s; a refused token ends the polling with one line that names its variable. Whatever goes wrong with Telegram, the API stays up, and starts without waiting for it.
- **The token** is `ACTIO_TELEGRAM_BOT_TOKEN`, which `compose.yaml` gives the API alone, from `TELEGRAM_BOT_TOKEN` in `.env`. The end-to-end stack sets it empty, always: a stack that polled with a real token, from the shell it was started in, would take the real bot's messages. A test in `deploy/tests/` holds both.

## Consequences

- **A person can talk to the installation from their phone,** through Telegram, without an account of the page, and the installation needs no address the world can reach.
- **Every chat costs the installation as a guest does,** on the guests' plan, and for as long as it goes on writing: 30 new ones an hour by default, the new guests' limit, so what the bot can cost grows with the chats it has.
- **The installation is reachable from outside** while the token is set, by anyone who finds the bot, even when it runs on a laptop.

### What it leaves

- **the answer arrives whole:** nothing is shown while it is written but Telegram's "typing", and there is no way to stop it;
- **Markdown isn't drawn:** the answer goes as the plain text the model wrote;
- **groups, files, voice notes, documents and the chat's tools** are not taken; a photo or a voice note is answered that only text can be read;
- **several messages are answered one by one,** never as one question;
- **a chat can't be linked to an account of the page,** and keeps the guests' plan;
- **an answer may be sent twice** after a crash between its end and its send: Telegram has no key against it;
- **one installation per token:** a second one's poll takes the messages from the first, which says so once in its log;
- **the person told that too many new people are writing loses that message:** nothing of it is kept.

### How to reverse it

Unset the token: nothing is polled, and nothing else changes. In the code: `actio.channels` and its layer in `pyproject.toml`, its line in `actio.tables`, migration 0026 down, which drops both tables and leaves the guests to the sweep, `TelegramBot` in `actio.app`, the setting and its lines in `compose.yaml`, `compose.e2e.yaml`, `scripts/with-dev-env.sh` and `.env.example`, `sessions.new_guest` and `keep_guest`, `with_title` of `starting.begin`, the shared names `TOO_MANY_MESSAGES`, `too_fast`, `GUESTS_ADDRESS` and `TURNS_USER`, and the tests that hold them.

## Measured

On 2026-12-17, by a probe outside the repository, on Telegram's server, with the maintainer's bot and no message sent to anyone:

- two polls with one token: the newer one waited on, and the older was answered 409 as it came, "terminated by other getUpdates request";
- a wrong secret is 401 `Unauthorized`; a text that isn't a token's form is 404 `Not Found`, as a method that doesn't exist is;
- a poll with a `timeout` of 50 s was answered empty after 50.3 s, and one with messages waiting after 0.2 s, the same ones each time while no `offset` confirmed them;
- an unknown chat and an empty text are each a 400, and the HTTP status is the answer's `error_code`.

Read in Telegram's documentation of that day (Bot API 10.5, of 2026-11-22), and not measured: an update nobody confirmed is kept for 24 hours at the most; a poll doesn't work while a webhook is set; a message has 1 to 4,096 characters, and a chat takes about one a second, with short bursts, then answers 429 with `retry_after`; `typing` shows for 5 seconds or less; an id has up to 52 bits. The documentation names no header for the token, and no key against a message sent twice.

Neither measured nor read there: that a person who blocked the bot is a 403, and whether a message's 4,096 characters are counted as UTF-16 code units, which is the safe side of the two readings.

## Revisions

### 2026-12-18: an answer's Markdown is drawn, and a plain message's 4,096 are characters

Since [ADR 0078](0078-an-answers-markdown-is-drawn-as-rich-html-that-actio-writes.md), what a model wrote is drawn: it is sent as rich messages of HTML that Actio writes of its Markdown, and Actio's own sentences, a refusal, an explanation, the greeting, are sent as plain texts, as before, each a message of its own after the words. "Markdown isn't drawn", above, no longer holds.

A plain message's 4,096 characters were measured that day: they are counted as characters, not as UTF-16 code units, since 4,096 emoji were taken and 4,097 letters refused. `replies.cut` still counts code units, on the safe side.

### 2026-12-18: an answer is shown while it is written, and can be stopped

Since [ADR 0079](0079-a-telegram-answer-is-shown-while-it-is-written-and-its-stop-stops-it.md), an answer is shown in the chat while it is written, about once a second, as the draft of a rich message, and the draft's Stop stops its turn, as the page's Stop does: the turn is answered with what it wrote. "The answer arrives whole", above, no longer holds, but in an app that shows no draft. The poll asks for two kinds of update, `message` and `stopped_message_generation`, a press of the Stop, which is kept nowhere. "A turn interrupted by a stop", under "After a stop or a crash" above, is the process's stop.

### 2026-12-18: a chat's question is answered from the installation's knowledge base

Since [ADR 0080](0080-an-installations-knowledge-base-is-documents-of-no-account-which-a-channels-chats-are-answered-from.md), an installation has a knowledge base, documents of no account that `actio knowledge` loads, and a chat's question is searched among its `ready` ones and answered from the passages found, as a question in the page is from its conversation's documents: under "Answering" above, the question is begun with the knowledge base too (`knowledge=True`). A refusal is still the sentence the page shows, but for a question that couldn't be embedded, which a chat is told can't be looked up right now (`CANT_BE_LOOKED_UP`). With no knowledge base, nothing changed. The rest of this record stands.

### 2026-12-18: the bot says whose assistant it is

Since [ADR 0081](0081-a-channels-model-is-told-whom-it-answers-for-and-of-its-passages-in-a-chats-words.md), an installation may say whom its channels answer for, `ACTIO_CHANNELS_ANSWER_FOR`, which `compose.yaml` gives the API alone, as it gives the token. A chat's model is told that it is their AI assistant, not a person, in the place of "You are a helpful assistant.", and the assistant of "this service" where the installation names nobody; so under "Answering" above, a question is no longer begun exactly as the page's are: its model is told who it is, and what the knowledge base's passages are, in a chat's words. `/start` is answered with a greeting that names them, and as before where nobody is named. So the revision before this one no longer holds where it says "With no knowledge base, nothing changed": with none, a chat's model is still told who it is. The rest of this record stands.

### 2026-12-18: a request for a person is answered by rules

Since [ADR 0082](0082-a-chat-that-asks-for-a-person-is-recognised-by-rules-and-told-that-none-can-take-it-over.md), a text that asks for a person in the assistant's place, in English or in Turkish, as Actio's rules recognise one, is no question: under "Answering" above, it is answered with a sentence of Actio's own, in its language, that nobody can take the chat over, and asks no model and is counted against no pace, as `/start` and `/new` don't and aren't. The chat keeps when it first asked, on its row of `channel_chats` (migration 0028), and the bot answers its next messages as before. The rest of this record stands.

### 2026-12-19: a second channel, which comes by a webhook

Since [ADR 0083](0083-a-whatsapp-chat-is-a-guest-whose-messages-meta-delivers-to-a-webhook.md), an installation may have a WhatsApp number beside its bot, whose messages Meta delivers to a webhook of the API's, since Meta has no poll: the option this record left for later is taken there, for WhatsApp alone, and the bot is polled as before. It reuses what this record built: the tables, with `whatsapp` among the channels' check (migration 0029); a chat a guest of its own, kept 30 days after its last message; a message stored before it is confirmed, which there is the webhook's 200; and the answering, in the API's process, by the one order a turn has. What both channels do as a message arrives, under "Taking in" above, kept and its chat woken, a new chat counted against the new guests' limit under the channel's name and told once, is written once, in `actio.channels.arrivals`, and so is how both clients ask, through a transport alone, in `actio.channels.calls`: under "The client" above, `telegram` is no longer the one module of the channels that imports the HTTP client, the two clients and `calls` are. `replies` is told what a channel can do where its `Replies` is made: Telegram draws, shows drafts and is told every 4 seconds that an answer is being written, as before. The rest of this record stands.

### 2026-12-22: several messages sent in a burst are one question

Since [ADR 0085](0085-several-messages-a-chat-sends-in-a-burst-are-answered-as-one.md), a chat's messages are answered a burst at a time, once the chat has fallen quiet, 2.5 seconds after its newest message and 8 after its oldest at the most: questions sent so are one question, with one turn and one answer, counted once against the pace, under the first message's id, and the others are settled in the transaction that begins its turn. So under "Decision" and "Answering" above "one at a time" no longer holds, and "several messages are answered one by one", under "What it leaves", is done there. A command is still answered alone, and at once. The rest of this record stands.

### 2026-12-22: a third table, what a chat wrote to ask for a person

Since [ADR 0086](0086-the-inbox-reads-the-chats-that-asked-for-a-person-for-an-account-whose-plan-allows-it.md), a request for a person is kept whole, as a line of its chat, in a table beside the two of "The tables" above, `channel_lines` (migration 0030), which goes with the chat as they do. An account whose plan includes the inbox reads the chats that asked, and what was said in them. The rest of this record stands.

### 2026-12-22: the checks of the log read every phase of a test

"The log says ids of Actio's, kinds and numbers alone", and the same of the WhatsApp number's log in ADR 0083, were each held by a fixture that looks at a test's log once the test is over, for the token, the secrets, a chat's id on its channel and a phone number. Those fixtures saw nothing of the test.

**Why only now.** The review of the inbox's reading ([ADR 0086](0086-the-inbox-reads-the-chats-that-asked-for-a-person-for-an-account-whose-plan-allows-it.md)) read such a fixture in the step's new test file against pytest's own source: pytest keeps a test's log by phase, its set-up, its call and its teardown, and `caplog.text` and `caplog.records` give the phase that is running. After a fixture's `yield` that is the teardown. Four files of tests had had the same fixture since the Telegram bot and the WhatsApp number were built, and no planted line had ever been asked of them at a level no test compares.

**Decided.** One fixture, `logged`, in the API tests' `conftest.py`, gives a test's lines of all three phases, as one text; the five fixtures ask it, in `test_telegram.py`, `test_whatsapp.py`, `test_channels_api.py`, `test_whatsapp_api.py` and `test_inbox_api.py`. `conventions/api/tests.md` has the rule.

**Measured** on 2026-12-22:

- **What a fixture sees after its `yield`,** by a test of three lines, one logged in each phase: `caplog.text` and `caplog.records` held the teardown's line alone, and `caplog.get_records` each phase's own.
- **No line held a secret.** With the five fixtures mended, the 444 tests of those five files pass.
- **The mended checks see a line of the test itself.** In a scratch copy, one line at a time, each at `debug`: the Telegram client saying the address it asks, which holds the token; the WhatsApp client saying its `Authorization` header; a chat's task saying the chat's id on its channel; and the inbox's reading saying it. Each failed a test, at its teardown.

**What it leaves:** no test holds the fixture `logged` itself. A check written with `caplog.text` after a `yield` again would pass as these did, and reading alone keeps the rule.

### 2026-12-22: a chat may be taken over by a person

Since [ADR 0087](0087-a-chat-that-asked-for-a-person-is-taken-over-by-an-account-of-the-inbox-which-answers-in-it-and-hands-it-back.md), a chat that asked for a person may be taken over by an account of the inbox: until it is handed back, "Answering" above doesn't hold for its texts, which are kept for whoever has it, asked of no model and counted against nothing, and what that person answers is sent through the same client, once. The rest of this record stands.

### 2026-12-25: a channel's new chats have a limit of their own

"A new chat counts against the new guests' limit", under "Taking in" above, held a channel to the number of a visitor's address, `ACTIO_LIMIT_GUESTS_PER_ADDRESS`. No one number fits both. A public installation lets an address start 3 guests a day ([ADR 0020](0020-usage-limits-on-turns.md), revision of 2026-12-24): enough for a visitor of the page, and far too few for a bot, whose new chats are many people's. Raised for the bot, it was raised for every visitor.

**A channel's new chats count against `ACTIO_LIMIT_GUESTS_PER_CHANNEL` now:** `30/hour` by default, what a channel had, and `30/day` with `compose.demo.yaml`, unless `.env` says another number. Each channel still has a bucket of its own, and a new person past the limit is told what they were told before.

**On an upgrade:** an installation that had lowered `ACTIO_LIMIT_GUESTS_PER_ADDRESS` to hold its bot back has to set the new one now, or the bot takes 30 new people an hour, 30 a day with the overlay. One that had raised it for its bot has to move that number to the new one, or the bot is held to those 30, and can take the old line out unless its visitors need it. The log's line of a refusal says "the new chats' limit" now, which is this one.

Two passages of ADR 0020 no longer hold: that a bot takes 3 new people a day with the overlay, at the end of its revision of 2026-12-24, and that a demo with a bot has to raise the guests' limit for every visitor, at the end of that of 2026-12-25. The rest of this record stands.
