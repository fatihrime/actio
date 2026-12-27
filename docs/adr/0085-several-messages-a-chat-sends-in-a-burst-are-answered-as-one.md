# 0085. Several messages a chat sends in a burst are answered as one

- **Status:** accepted
- **Date:** 2026-12-22

## Context

On Telegram and on WhatsApp a person often writes one thought as several messages: "hi", "my brakes squeak", "what do I do". Each was a question of its own, asked of the model one after the other ([ADR 0077](0077-a-telegram-chat-is-a-guest-whose-messages-are-fetched-by-the-apis-process.md), "What it leaves"): the first was asked without the others, so that a greeting got an answer, and half a question got one, before the question was whole. Each cost a turn, and counted against the chat's pace. Pictures sent together were each answered that only text can be read.

What the choice had to fit:

- **What a chat has written is known only a message at a time.** No channel tells the installation that a person is still writing.
- **A message is kept before its channel is told it was had, and waits in its table until it is answered** (ADR 0077): nothing of a burst may live in memory alone, or a restart would lose it.
- **A message's id is its question's,** by which one asked already is found after a stop or a crash, and answered from its record, never asked twice.
- **What was sent can't be taken back,** and a turn's tokens are counted once its model wrote them, whether or not anyone reads them ([ADR 0020](0020-usage-limits-on-turns.md)).
- **A model is shown a message's parts with nothing between them:** two texts would run together.
- **What a chat is sent, and in which order, is `replies`',** which asks no channel's name ([ADR 0083](0083-a-whatsapp-chat-is-a-guest-whose-messages-meta-delivers-to-a-webhook.md)).

## Options considered

1. **One by one** (as it was).
    - Pro: nothing waits, and each answer is to one message.
    - Con: a thought in three messages is three answers, the first two to half of it.
2. **Wait until the chat has fallen quiet, and answer what waits by then as one** (chosen).
    - Pro: one question, one turn, one answer, and nothing to take back.
    - Con: every answer begins later by the wait, also to the one message that was all.
3. **Begin at once, and when another message comes, stop the turn and ask again with both.**
    - Pro: no wait for a message sent alone.
    - Con: a stopped turn's tokens are counted, and its request is spent at its model's provider ([ADR 0030](0030-the-providers-budgets-are-counted.md)), once for each message of a burst; a draft is shown and withdrawn; and an answer short enough to be sent before the second message comes can't be taken back.
4. **A model asked whether the person has finished.**
    - Pro: it reads what was written, where a clock doesn't.
    - Con: a request more for every message, at its model's server and of its provider's budget, before anything is answered, and a small model's judgement, which nothing here measured.

## Decision

**A chat's task waits until its chat has fallen quiet, a short time, and answers its first waiting message and those straight after it of its kind as one: questions are one question, asked once, answered once and counted once, and the messages after the first are settled in the transaction that begins its turn.**

- **Where:** `actio.channels.replies`, with two functions of `inbox`, the read of a chat's waiting messages and the settle of several: written once, the same on every channel. No table, migration, route or setting changed.
- **The wait:** until the chat's newest waiting message has waited 2.5 seconds (`QUIET_S`), and its oldest 8 at the most (`HELD_AT_MOST_S`), so that someone who goes on writing is answered all the same. Both go by when each message was taken in and by the clock the app hands in. What is left is worked out by one pure function (`quiet_left`), and never longer than `QUIET_S`, so that a clock set back holds no chat up. A message of the chat that is kept ends the wait, and what is left is worked out anew: the wait slides with each message. One kept between the task's read of the chat and the start of its wait ends that wait at once. A wait that nothing ended is over, and what was read last is answered.
- **There is no wait** where nothing is left of it, as for messages that waited through the answer before theirs or through a restart; for a command that waits first, since nothing is answered with it; and once ten messages wait, as many as are answered as one. Nothing is shown in the chat meanwhile: the typing line begins with the turn. One chat's wait holds up no other. The process's stop ends it: nothing is begun, and the messages wait for the next start.
- **A burst** (`burst_of`) is the first waiting message and those straight after it of its kind, ten at the most (`BURST_AT_MOST`). There are four kinds, and each message is told by itself, by the rules one was told by before: one that can't be read, a command, a request for a person ([ADR 0082](0082-a-chat-that-asks-for-a-person-is-recognised-by-rules-and-told-that-none-can-take-it-over.md)), and a question. A command is always alone. What waits behind a burst is the next one.
- **The rules for a person are given a message's first 4,096 characters alone** (`PERSON_READ_AT_MOST`), as many as Telegram's longest message has. Their time grows with the text, they run in the API's process, and a burst has them read up to ten messages at once, where a WhatsApp delivery may hold a text of 2,000,000 characters. One function asks them (`_asks_for_a_person`), for what a message is told to be and for what it is answered by, so that the two never differ.
- **A burst is answered once,** with what one message of its kind is answered with: pictures, that only text can be read; requests for a person, that nobody can take the chat over, in the first one's language, the chat keeping the first one's time; questions, by their one answer.
- **Questions are one question:** their texts as they were kept, in their order, a line's end between, in one part, under the first message's id. It is counted once against the chat's pace, however many messages it is made of.
- **The others are settled in the transaction that begins its turn:** their text is the question's from then on, and the first message carries the question by its id. A begin that isn't committed, since the process was told to stop or Postgres went away, settles none of them, and all are asked at the next try. The first is settled once the answer was sent, as a message was before.
- **Where no turn is begun,** a refusal such as a limit reached, pictures, and requests for a person, the one sentence is sent, and every message of the burst is settled together after it.
- **Where the first message was asked already,** by a process that ended before it sent the answer, the record answers it alone, and settles it alone. What was asked with it was settled with its turn; those that still wait behind it were no part of its question, and are the chat's next burst.
- **While the turn runs,** the chat is told so by the id of the burst's newest message, which on WhatsApp is the read receipt: Meta's documentation says that marking a message read marks the earlier ones too, as read on 2026-12-18, not seen. A question asked once more, after a stop cut its answer short, is told by its first message's id, the only one of them that still waits. Telegram's drafts have the number the first message's id makes, and their Stop stops the turn by it ([ADR 0079](0079-a-telegram-answer-is-shown-while-it-is-written-and-its-stop-stops-it.md)).
- **A message kept while the answer is being written** joins nothing: it is the next burst, asked with that answer in its history.
- **The log** says one line at `info` for a burst of more than one message, the first one's id of Actio's and their count, never a text.

## Consequences

- **Easier:**
    - a thought written in several messages is asked whole, and answered once;
    - it costs one turn, and one of the chat's questions in a short time, where it cost several;
    - pictures that wait together are told once that only text can be read.
- **Harder:**
    - every answer to a message that isn't a command begins 2.5 seconds later, also where the message was all the person had to write, unless it had waited that long already;
    - a chat's pace counts a burst of ten as one question. What its answer costs is still held by the usage limits.

### What it leaves

- **the two times and the ten are a choice,** no setting, and were measured on nobody's chats;
- **nothing is shown in the chat during the wait,** neither typing nor a read receipt;
- **a message that comes while an answer is written joins nothing:** the answer isn't stopped for it, and it is the next question;
- **each message is read by the rules for a person alone,** so a request written over two messages isn't one, and a question beside a request gets two answers;
- **a question after a request, and one after a command, is a burst of its own,** with a wait of its own where it hasn't waited long enough;
- **ten long messages together may be past a model's window,** where each alone wasn't: the chat is told that the conversation is too long for the model, as it is for one message;
- **the rules for a person read each message of a burst at once,** in the API's process, and the first once more, for its language: a message sent alone is read twice, and ten of the costliest eleven times, each for 12 to 13 ms at the most, about 140 ms in one go, reckoned from one reading and not measured;
- **a request for a person that begins after a message's first 4,096 characters is no request:** the message is a question. Only a WhatsApp text can be that long;
- **a question is counted against the pace again where its try starts over:** Postgres or Valkey away, or the process told to stop, after the count and before its turn was committed. So it was for one message; a chat at the end of its pace is then told that it writes too fast, and the whole burst is settled with that;
- **a question asked once more after a stop is shown as being written by its first message,** so that on WhatsApp those after it are marked read by that answer only where they were before the stop;
- **how an album, or a long text a person pastes, is delivered** by Telegram and by WhatsApp, in how many messages and how far apart, was not seen.

### How to reverse it

`BURST_AT_MOST = 1` with `QUIET_S = 0`, in `replies`: each message is answered alone, and no chat is waited for, as before. The first is enough by itself, since as many messages as are answered as one are never waited for; the second alone takes the wait away, and leaves messages that waited behind an answer one question. Both channels' app tests, as they stood before this record, pass with the two, in a copy of the tree. In the code: `quiet`, `quiet_left`, `burst_of`, `_more_came` and their constants in `replies`, whose functions then take one message again; `inbox.waiting_messages` and `settle`, of one message each; the rule in `conventions/api/channels.md` with its opening words in `apps/api/AGENTS.md`, and what the fourth rule there says of a burst; the lines in the two guides; and the tests that hold them. No row has to be changed: a message settled with another's question is as settled as any.

## Measured

On 2026-12-22, on an M1 Pro with 16 GB.

- **A look through a real stack:** one of `make up`'s shape, of its own, with the shipped model, the WhatsApp channel on with made-up settings and its texts asked of the stand-in on the same machine ([the guide](../guides/whatsapp.md)), Velora Cycles' ten help pages as its knowledge base; nothing was asked of Meta. Lines were typed by a script, each with its time:
    - three lines 1.02 s apart, "Hi", "my rear brake squeaks since yesterday" and "what should I do?", were one question, kept as their texts with a line's end between, with one read receipt and one answer. Its turn began 2.507 s after the last of them was taken in, and the answer was written in 12.3 s;
    - a line typed alone, a minute after that answer: its turn began 2.505 s after it was taken in. Its read receipt came 1.8 s after that, where the first question's came 0.2 s after its turn began: that is what a turn's begin takes, which nothing here changed, and the difference wasn't looked into;
    - `/new` was answered 70 ms after it was typed;
    - two requests for a person 1.03 s apart were answered with the sentence once, 2.5 s after the second was typed, and the chat kept the first one's time;
    - all seven messages were settled, none with a text, and the log said two lines of messages answered as one, of three and of two.
- **Not seen:** a Telegram chat, where the same code waits and joins, and a burst's drafts and their Stop are held by tests against a stand-in alone; and a phone, of either service.
- **What the rules for a person take of a long text** is in [ADR 0082](0082-a-chat-that-asks-for-a-person-is-recognised-by-rules-and-told-that-none-can-take-it-over.md)'s revision of this day: 12.8 ms of 4,096 characters, 6.3 s of 2,000,000.
- **The tests that were there:** of the 201 tests of `test_channels.py`, `test_channels_api.py` and `test_whatsapp_api.py` before this record, 16 woke a chat whose task was alive, counted by a wrapper around `Replies.wake`. In three of them a chat's two messages could both wait before the first one's turn began: the test of a question past the pace, of a new chat's two messages delivered at once, and of a delivery's messages of two chats. Each was changed on purpose to hold one question of the two, with the wait held by the test. The other thirteen stand as they were.
- **Whether a test goes by which coroutine runs first:** the three files, 238 tests, ran ten times in a row, four of them beside six busy processes, and none failed.
- **The way back:** with `QUIET_S = 0` and `BURST_AT_MOST = 1`, the two files of app tests as they stood before this record pass, 182 tests, in a copy of the tree.
- **The checks' own worth:** of 51 mistakes planted in a copy of the tree, one at a time, in the wait and what is left of it, the chat's task, the burst and its kinds, what is settled and when, what is counted, the typing line and the drafts' number, a request for a person, the log's line and what the rules for a person are given, the tests caught 50 at first. The one they let through left a message without a task where it was kept while its chat was read and found empty: a guard that stood before this record, with no test, and has one since.

## Revisions

### 2026-12-22: a chat a person has taken over is not waited for

Since [ADR 0087](0087-a-chat-that-asked-for-a-person-is-taken-over-by-an-account-of-the-inbox-which-answers-in-it-and-hands-it-back.md), a chat's task asks, at each read of the chat's waiting messages and before any wait, whether a person of the installation has taken the chat over. While one has, the texts that wait are no burst: each is kept as a line of the chat and settled at once, whatever its kind, and nothing is answered. A take-over ends the wait as a message does, so that what a chat was waited for is kept for whoever took it. A picture is waited for and answered as before. The rest of this record stands, for a chat nobody has.

### 2026-12-27: a burst was seen in a Telegram chat, on a phone

What no longer holds: under "Measured", of what was not seen, a Telegram chat, and a phone for Telegram. On 2026-12-22, after this record was written, a burst was typed in Telegram's app on a phone, to a bot of the stack as `make up` runs it:

- **three texts, 1.9 s and 2.2 s apart, were one question:** its turn began 2.5 s after the third, it was answered once, 11.7 s later, and the log said that the first of three messages of its chat are answered as one;
- **an album of two pictures came as two messages, 10 ms apart,** and was answered that only text can be read, once, 2.7 s later.

Still not seen: a long text that a person pastes, which Telegram's app cuts past 4,096 characters, and anything of a burst on WhatsApp, where the stand-in for Meta is all that was typed at. The look said nothing of the answer's drafts or of their Stop, which the tests hold against a stand-in.
