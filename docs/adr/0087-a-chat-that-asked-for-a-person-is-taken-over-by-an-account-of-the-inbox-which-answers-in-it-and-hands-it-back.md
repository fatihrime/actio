# 0087. A chat that asked for a person is taken over by an account of the inbox, which answers in it and hands it back

- **Status:** accepted
- **Date:** 2026-12-22

## Context

A chat on one of the installation's channels that asks for a person is told that nobody can take it over, and keeps when it asked and what it wrote to ask ([ADR 0082](0082-a-chat-that-asks-for-a-person-is-recognised-by-rules-and-told-that-none-can-take-it-over.md)). An account whose plan has `inbox = true` reads those chats, and what was said in one ([ADR 0086](0086-the-inbox-reads-the-chats-that-asked-for-a-person-for-an-account-whose-plan-allows-it.md)). It could do nothing about them: whoever read that a person was waiting had no way to answer, and the bot went on.

This record is the inbox's second step: such an account takes a chat over, answers in it, and hands it back. The inbox's page, and what the bot and its model say of a person, come after it.

What the choice had to fit:

- **A chat's messages are answered by a task in the API's process,** a burst at a time, once the chat has fallen quiet ([ADR 0085](0085-several-messages-a-chat-sends-in-a-burst-are-answered-as-one.md)): whoever takes a chat over does so beside that task, which may be waiting, or have an answer under way.
- **A message waits in its table until it is settled,** and is taken up again at the next start ([ADR 0077](0077-a-telegram-chat-is-a-guest-whose-messages-are-fetched-by-the-apis-process.md)): one that nobody settles is answered by the bot in the end.
- **What a channel's model is told was measured,** its history among it ([ADR 0081](0081-a-channels-model-is-told-whom-it-answers-for-and-of-its-passages-in-a-chats-words.md)), and the bot says that it is an AI: a person must not be taken for it, nor it for a person.
- **A send can take seconds, and fail:** a call to a channel is given 15 s, Telegram refuses a bot the person blocked, and Meta takes a text only within 24 hours of the person's last message, code 131047 ([ADR 0083](0083-a-whatsapp-chat-is-a-guest-whose-messages-meta-delivers-to-a-webhook.md)).
- **A channel such as Telegram has no key against a text sent twice** (ADR 0077): one whose line is lost can't be sent again unseen.
- **Several people may have the inbox,** and any of them may be away, or have had their account deleted.

## Options considered

1. **Who answers in a chat that is taken:**
    1. **The account that took it alone, while any account of the inbox hands it back** (chosen).
        - Pro: one writer a chat, so that two people don't answer over each other; and no chat is held by somebody who is away.
        - Con: a colleague who wants to answer hands the chat back and waits for it to ask again.
    2. **Any account of the inbox.**
        - Con: two people answer one question, each without seeing the other write.
2. **An answer of the bot's that is being written at the take-over:**
    1. **It ends as it would have, and is sent** (chosen).
        - Pro: the window is one answer, and nothing new can go wrong in it.
        - Con: an answer of the bot's may arrive after the sentence that a person took over.
    2. **It is stopped, and what it wrote is not sent.**
        - Con: the chat's running turn has to be found and its answer swallowed, in the one place that promises that no message is lost.
    3. **The take-over is refused while one is written.**
        - Con: the person clicks again, for a wait they can't see the end of.
3. **What the chat writes while it is taken:**
    1. **It is kept as lines of the chat, and settled** (chosen).
    2. **It is kept as messages of its conversation.**
        - Con: its model would be shown them at the chat's next question, which changes measured words, and in them questions that somebody else answered.
    3. **It is left waiting.**
        - Con: at the hand-back the bot would answer all of it, a pile of questions somebody else has answered.
4. **The chat's conversation after the hand-back:**
    1. **A new one, as after `/new`** (chosen).
    2. **The one before.**
        - Con: its model was shown nothing of what the person and the staff wrote, and would answer as if that had never happened.
    3. **The one before, its model shown the exchange.**
        - Con: text of two writers in what a model is told is a step of its own, to be measured first.
5. **An answer's line:**
    1. **Kept once it was sent** (chosen).
        - Con: a line that can't be kept after its send was sent, and isn't shown.
    2. **Kept before it is sent.**
        - Con: it would show as said what never arrived; or a transaction would be held open across the channel's call, and with it the chat's row, for up to 15 s.
6. **The language a chat is told in:**
    1. **Worked out from its request's line, by the rules that recognised it** (chosen): the line is there, and the rules already say it.
    2. **A column on the chat's row.**
        - Con: a second place that says what the first one does.
7. **What lets an account answer:**
    1. **The plan's one key, `inbox`** (chosen): who reads what strangers wrote may answer them.
    2. **A second key.**
        - Con: a second thing to give the same people.

## Decision

**An account whose plan has `inbox = true` takes over a chat that asked for a person, one that nobody has. While the chat is taken, the bot answers nothing in it: what it writes is kept as lines for the inbox, and what the account answers is sent through the chat's channel and then kept as a line too. Any account of the inbox hands the chat back, which has then asked for nobody, and whose next question starts a new conversation. The chat is told of both, in the language it asked in.**

- **What is kept** (migration 0031): on a chat's row, `taken_at` and `taken_by`, when it was taken over and by which account. A chat is taken while `taken_at` is set, whatever `taken_by` holds: an account that is deleted leaves its chats taken, by nobody, for another to hand back. On a line, `by`, the `person` who writes to the installation or its `staff`, and `written_by`, which account of the staff's. Checks hold that only a taken chat says who took it, and only a line of the staff's which account wrote it. Each of the two keys that point at an account has an index, of the rows that have one alone, since the guests' sweep deletes accounts in batches and each delete looks every such key up.
- **The bot passes a taken chat over** at each read of the chat's waiting messages, before it waits for the chat to fall quiet (`Replies._chat`). The texts that wait first are handed to one function of the tables, `inbox.keep_if_taken`, which reads who has the chat with its row held (`FOR UPDATE`) and, where it is taken, keeps each as a line, whole, by when it came in, and settles it, all in one unit of work. So a take-over or a hand-back, each a change of that row, comes wholly before it or wholly after it. No model is asked, no turn begun, nothing counted, and nothing sent or shown; a command and a request for a person are texts as any other there. **A message that can't be read is answered so,** taken or not: it is true whoever answers, and nobody in the inbox could see a picture. One line at `info` says how many messages were kept, by the chat's id of Actio's. Three things hold what the chat was told:
    - **a question that is looked at again is asked who has its chat first** (`Replies._asked`), as after the minute a turn of a process that is gone is waited for: taken over meanwhile, no turn is begun for it;
    - **a message that was asked already is kept as no line:** its answer never reached the chat, but its conversation holds it, under the message's own id, and the chat's lines are read with that. It is settled, and stands there once;
    - **a chat holds on to a question's conversation only where it still holds the one read for it** (`inbox.hold_on_to`): handed back while a question was begun, it keeps none, and its next question starts a new one.
- **The three routes,** `actio.api.inbox`, each for `InboxReader`, by the rules of `actio.channels.handover`, whose functions change rows, never commit, and refuse by exceptions of their own:
    - `POST /api/inbox/{chat_id}/take-over`: 404 as the read's; 409 for a chat this account, or another, has already; 409 where the chat's channel isn't connected, nothing changed. The take is committed, the chat's task is woken (`Replies.wake`), so that what waited for the chat to fall quiet is kept at once, and then the chat is told. Of two accounts at once the first has it;
    - `POST /api/inbox/{chat_id}/lines`, with a `text`, the white space at its ends taken off, of 1 to 4,096 UTF-16 code units, so that an answer is always one message of either channel: 409 for a chat nobody has taken, or another account has, or that isn't connected. It is sent once, as it is written, holding no connection to the database: a refusal of the channel's is a 409 that says what may be behind it, and a failure for now, or a wait it asks for, a 503; neither keeps a line. Sent, it is kept, dated by the clock read after the send, also where the chat was handed back meanwhile, and answered 201, as the read says a line;
    - `POST /api/inbox/{chat_id}/hand-back`: 409 for a chat nobody has taken. One statement empties who has it and since when, when it asked, and its conversation. The chat leaves the list, and is a 404 by its id until it asks again: the mark of ADR 0082 is cleared here.
- **The chat is told** at the take-over and at the hand-back, once, in one of Actio's own sentences, `replies.TAKEN_OVER` and `replies.HANDED_BACK`, each in English and in Turkish and held to the character by one test: without them a person couldn't tell who answers, and after a hand-back would take the AI for the person before. A send that fails changes nothing of the take-over or the hand-back: the answer says `told: false`, and one line at `warning` says the kind.
- **The language** is that of the chat's request, the first since it was last handed back, which is the earliest line of the person's at or after `person_asked_at`, by the rules that recognise one, asked in their one place (`replies.asks_for_a_person`); English where no request is kept, or the rules find none in it.
- **The channels that run are handed to the routes** as one registry the app builds at its start (`app.state.channels`, `replies.Connected`), by a chat's channel and the installation's account on it, each leading to that channel's `Replies`: `Replies.say` sends one text once, and `Replies.wake` has a chat read again. A chat of a channel that is off, or of another bot than the one whose token the installation has now, isn't in it, and is only handed back.
- **The two reads say more:** each chat, `taken_at` and `taken_by_you`, whether the account that asks is the one that took it; a line's `by` has a third value, `staff`; and a chat's `request` is the first since it was last handed back, the earliest of the person's lines at or after `person_asked_at`, whatever it asked with later, no longer its earliest line of all, which after a hand-back would be a request that was dealt with. No answer says another account's id, a chat's id on its channel or the installation's account there, and no line of the log a text or any of the latter.
- **The sentences of ADR 0082 stay,** to the character, and so does what the model is told: until the next steps change them, the bot still says to who asks that nobody can take the chat over.

## Consequences

- **Easier:**
    - a person who gave up on the assistant is answered by a person, in the chat they are in;
    - whoever answers reads what was said before, and what the chat writes meanwhile, in one place;
    - the inbox's list is worked off: a chat that was dealt with leaves it.
- **Harder:**
    - a chat that is taken is answered by nobody but its account, for as long as that takes;
    - every read of a chat's waiting messages holds the chat's row for a moment, and asks who has it;
    - what a chat writes while it is taken is kept for as long as the chat, as a request is.

### What it leaves

- **the bot's sentence to a request still says that nobody can take the chat over,** until the next steps change it: the person is told so, and then that a person has;
- **no page yet:** five routes, for a program or a shell with an account's session;
- **a taken chat stays taken until somebody hands it back:** nothing hands it back by itself, so a chat that is forgotten is answered by nobody;
- **a chat can't be passed from one account to another:** handed back, it is off the list, and nobody can take it over until it asks again;
- **a chat that asked can't be taken off the list without taking it over,** which tells it twice, at the take-over and at the hand-back;
- **the model is shown nothing of what the person and the staff wrote,** and the chat's conversation before is let go of with it;
- **an answer of the bot's that was being written, or begun, at the take-over still arrives,** after the sentence that a person took over: who has the chat is asked at each read of its waiting messages, and each time a question is looked at again, not in the transaction that begins a turn. Until that answer was sent, which a slow model or a channel tried again makes a minute or more, what the chat writes is in no line yet; and the sentence that nobody can take the chat over arrives after the one that a person has, where its send was tried again;
- **an answer that never reached the chat stands in its lines as said:** a question whose answer was recorded and not sent, its channel away or the process stopped, in a chat that is taken over before the bot comes back to it, is settled then, and its answer is sent no more. The inbox shows it as the assistant's, as it shows every answer that was recorded (ADR 0086);
- **a chat that had no conversation yet goes on in its first question's,** where it was taken over and handed back while that very question was begun: the sentence says a new one starts;
- **an answer is one plain text,** of 4,096 UTF-16 code units at the most, with no picture or file, and its Markdown isn't drawn;
- **a line that couldn't be kept after it was sent isn't shown,** and a click repeated sends twice;
- **the sentences at the take-over and at the hand-back are no lines,** as Actio's other sentences aren't, nor is the one that answers a photo;
- **a photo a taken chat sends isn't shown to whoever has it:** the chat is told that only text can be read;
- **on WhatsApp the messages of a taken chat aren't marked read,** and an answer after 24 hours of the person's silence doesn't arrive: Meta refuses it at once, the 409, or, as its documentation allows, takes it and says later that it failed, which is one line of the log, while the inbox shows its line as sent. Read, and not seen: the test account this was built against may not send (ADR 0083);
- **no answer says which account took a chat or wrote a line,** only whether it was the one who asks, of a chat;
- **the sentences name nobody,** also where the installation says whom it answers for.

### How to reverse it

Take `inbox` out of the plans file, once no chat is taken: nobody opens the inbox, and nobody takes a chat over. A chat that is still taken then stays so, and is answered by nobody: hand each back first. In the code: the three routes of `actio.api.inbox`, with `Channels` in `actio.api.dependencies` and the registry in `actio.app`, then `make openapi`; what `actio.channels.handover` changes, and `taken_at` and `taken_by` in its two reads; `inbox.keep_if_taken` and its two calls, in `Replies._chat` and `_asked`, the condition of `inbox.hold_on_to`, `Replies.say`, `Connected` and the two sentences; migration 0031 down, which deletes the staff's lines, drops who has each chat, and leaves the bot to answer them all again; the rule in `conventions/api/channels.md` with its opening words in `apps/api/AGENTS.md`, and what the rules before it say of a taken chat; the lines in the two guides, on the page of known limitations and in the two plans files; and the tests that hold them.

## Revisions

### 2026-12-22: the inbox has a page

Since [ADR 0088](0088-the-inbox-has-a-page-that-is-read-again-every-five-seconds-and-shows-what-was-written-as-plain-text.md), an account takes a chat over, answers in it and hands it back at `/inbox`: "no page yet", under "What it leaves", no longer holds. The five routes are as they were, and `GET /api/usage` says, by its member `inbox`, whether whoever asks may open them.

"A click repeated sends twice" holds of the route, and no longer of a click: the page sends nothing while an answer is being sent. An answer whose request came to nothing on its way back, as when the connection broke, may have been sent all the same, and is sent again when somebody presses again.

### 2026-12-25: a chat that asks is told that someone may take it over

Since [ADR 0090](0090-a-chat-that-asks-for-a-person-is-told-whether-one-may-take-it-over-and-its-model-is-told-the-words-that-ask-for-one.md), a request for a person is answered, where an account may open the inbox, that someone may take the chat over and that the chat is told if they do, and that nobody can only where no account may. "The bot's sentence to a request still says that nobody can take the chat over", under "What it leaves", no longer holds, nor does "The sentences of ADR 0082 stay … and so does what the model is told", under the decision: where a question speaks of a person, its model is told that it can't bring one into the chat, and the message that asks for one. What this record says of a sentence that arrives after the one that a person has the chat, where its send was tried again, holds of the new one. `TAKEN_OVER` and `HANDED_BACK` are as they were, and the rest of this record stands.
