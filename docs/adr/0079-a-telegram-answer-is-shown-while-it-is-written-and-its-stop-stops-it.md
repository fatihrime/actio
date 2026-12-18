# 0079. A Telegram answer is shown while it is written, and its Stop stops it

- **Status:** accepted
- **Date:** 2026-12-18

## Context

The installation's Telegram bot sent an answer whole, once its turn was recorded; meanwhile the chat only said that the bot was typing, and nobody could stop the answer ([ADR 0077](0077-a-telegram-chat-is-a-guest-whose-messages-are-fetched-by-the-apis-process.md), "What it leaves"). In the page an answer is read as it is written, and its Stop ends it, the turn recorded `stopped` with what it had written ([ADR 0022](0022-turns-that-run-apart-from-their-request.md)).

Telegram's Bot API has a draft of a message that a bot streams while it writes it: `sendMessageDraft`, of plain text, and `sendRichMessageDraft`, of a rich message, the form an answer is sent in since [ADR 0078](0078-an-answers-markdown-is-drawn-as-rich-html-that-actio-writes.md). Drafts under one number are animated as one text that grows. A draft is a preview of 30 seconds, gone when the bot sends a message: the message is what stays. A draft may have a Stop button, whose press the bot is told of in an update of its own, since the API's version 10.3, of 2026-08-24.

What the choice had to fit:

- **A turn ends early only through its `Halt`**, for whoever asked or at the shutdown ([ADR 0022](0022-turns-that-run-apart-from-their-request.md)): a person's Stop has to be the page's Stop.
- **What a chat is sent and in which order is `replies`',** which knows no channel's form, for WhatsApp ([ADR 0078](0078-an-answers-markdown-is-drawn-as-rich-html-that-actio-writes.md)).
- **Telegram takes only so many calls in a chat,** and says no pace for drafts (below).
- **Drawing an answer takes a while:** the writer reads the whole Markdown each time, 243 ms of 30,000 open brackets, measured.
- **A model writes in pieces of a few characters, many a second,** and Telegram took one draft a second (below).

## Options considered

1. **How the answer is shown:**
    1. **A rich draft, `sendRichMessageDraft`** (chosen): drawn by the writer that draws the message that follows, so that the answer doesn't change its look when it is sent, with a Stop button.
    2. **A plain draft, `sendMessageDraft`:** the Markdown as written, asterisks and all, while the message that follows is drawn; 4,096 characters at the most.
    3. **A sent message edited as the answer grows, `editMessageText`,** which bots did before drafts: each edit counts against a chat's pace of messages, which the answer's own parts share; a half answer persists in the chat after a crash; and no Stop.
2. **How a person stops it:**
    1. **The draft's Stop button** (chosen): where the answer is, and told to the bot by an update that names the chat and the draft.
    2. **A typed `/stop` alone:** works in any app, but it is a message, kept, and a chat's messages are answered one at a time, so it would wait behind the answer it is meant to stop. Later, beside the button, for an app that shows none.
3. **How often a draft is sent:**
    1. **About once a second, of the whole text so far** (chosen): what Telegram took for three minutes; slower in proportion past 4,000 characters, which each draft draws again.
    2. **Each piece the model writes:** many times what Telegram takes.

## Decision

**While an answer is written, the chat is shown it, about once a second, as the draft of a rich message, drawn by the writer that draws the final message; the draft's Stop stops the answer's turn as the page's Stop does, and what it wrote is sent as the message.**

- **Where:** `actio.channels.replies`, which hands the Markdown to the channel, never HTML (`Sender.send_draft`); and `actio.channels.telegram`, whose sender draws it in a thread, as it draws a message, and asks `sendRichMessageDraft` with `chat_id`, `draft_id`, `rich_message: {"html"}`, `can_stop: true` and `keep_on_stop: true`, and nothing else (`Telegram.send_rich_draft`). Nothing under `actio.chat` changed.
- **The draft's number** is one for each question, made of its message's id, `id.int % (2**53 - 1) + 1` (`replies.draft_number`): never 0, which Telegram refuses, the same after a restart, and a whole number that JSON carries exactly.
- **What a turn writes is noted** by the `emit` the channel's turn is answered with, which did nothing before: the text of its text parts, by their number, never the reasoning. It awaits nothing and raises nothing. The draft's Markdown is those texts joined as a recorded answer's are (`replies.words_of`), so that the last draft is the beginning of the message that follows.
- **A task beside the typing line's** sends the drafts while the turn runs: once the text has changed, a draft of the whole of it, then a pause of a second (`DRAFT_EVERY_S`), longer in proportion past 4,000 characters (`DRAFT_PACED_FROM`), through the channels' one pause, which a test replaces. No draft of a blank text; none of one longer than a message is drawn of, 30,000 characters, from where on the typing line alone goes on; and none once its Stop was asked for: Telegram still takes a draft under a stopped number, measured. The task is ended, cancelled and awaited, before the turn's answer is sent, as the typing line's is, so that a draft's call that never answers holds up neither.
- **A draft that fails changes nothing of the turn or of the message that follows:** told to wait, 429, nothing is sent until the wait is over, and that draft isn't sent again; refused, 403 or a 4xx but the 400 of a rich message Telegram won't draw, or words the writer won't write, as a list nested too deep or tables too large ([ADR 0078](0078-an-answers-markdown-is-drawn-as-rich-html-that-actio-writes.md)), no more drafts for that answer, since the same text, longer, would be read again each second for nothing; anything else, that 400 among them, that draft is let go and the next tried at its time. An error nobody expected ends that answer's drafts with one line, its kind and its line.
- **The poll asks for two kinds of update,** `message` and `stopped_message_generation`, a press of a draft's Stop, which is read when its chat is private and whole-numbered and its `draft_id` a whole number, never a `bool`, and handed to `replies` in no channel's form (`StopAsked`). It is kept nowhere, and confirmed whatever came of it.
- **A Stop stops only the answer of the chat it came from, under the number that chat's draft was written with** (`Replies.stop_answer`), from when its turn is handed to the runner until its outcome is had; another chat's, another number's and an ended answer's stop nothing. It is no coroutine, and holds up nothing: the answer's drafts end at once, and the runner stops the turn, `runner.stop`, in a task that `replies` keeps until it is done and its shutdown ends. One line in the log at `info`, of the message's id alone.
- **A stopped turn is answered with what it wrote, alone,** drawn, with no sentence after it, and one that wrote no words with "Stopped before anything was written.", plain (`STOPPED`): now, and from its record after a restart. Its credits are counted as any stopped turn's are. "The answer broke off" stays for a turn interrupted twice by the process's stops.

## Consequences

- **An answer reads in Telegram as it is written,** as in the page, and a person who sees it go wrong stops it, and keeps what was written.
- **A call to Telegram a second at the most for every answer being written,** fewer past 4,000 characters, each on a connection of its own, as every call is ([ADR 0077](0077-a-telegram-chat-is-a-guest-whose-messages-are-fetched-by-the-apis-process.md)), and the writer's time in a thread: for an answer of 30,000 characters written at 40 a second, 302 drafts and 2.3 s of drawing in its 750 s, and 21.8 s were it open brackets alone, reckoned at the pace as built (below).
- **An app that shows no draft gets the answer whole,** as before, with the typing line meanwhile.

### What it leaves

- **a typed `/stop`,** for an app that shows no draft or no Stop button;
- **the reasoning shown while it is written:** Telegram took a draft's `<tg-thinking>`, measured, and none is sent;
- **a draft kept past Telegram's 30 seconds,** when a model says nothing for that long, or while the message's sends are tried again: the chat shows nothing new until then;
- **an answer longer than 30,000 characters shown while it is written:** from there on, the typing line alone;
- **half-written Markdown made whole for a draft:** a `**` not yet closed shows as it is until it is;
- **a Stop that arrives while the API is stopped or restarting:** read at the next start, where it stops the answer to its question only if that is being asked again at that moment, under the same number, and stops nothing otherwise;
- **what an app older than Bot API 10.3 shows of a draft,** or one of the other apps, of its Stop: one was looked at;
- **whether a draft sent after the message that persists it shows again,** and what a person who blocked the bot answers a draft: neither was measured.

### How to reverse it

The answer goes back to arriving whole when `replies._run` starts no drafts' task, and the poll asks for `message` alone. In the code: `Sender.send_draft`, `Telegram.send_rich_draft` and its sender's `send_draft`, `replies.draft_number`, `words_of`, `_Writing`, `_drafts`, `DRAFT_EVERY_S` and `DRAFT_PACED_FROM`, `StopAsked`, `Replies.stop_answer` and its tasks, the Stop's reading in `telegram.read`, `STOPPED` and the stopped turn's branch of `said_of`, and the tests that hold them.

## Measured

On 2026-12-18, by probes outside the repository, on Telegram's Bot API 10.5, with the maintainer's bot and the maintainer's own chat: 290 draft calls and 4 silent messages, each deleted, and one message left in the chat that said the test was over. Read on Telegram's page that day:

- `sendRichMessageDraft` takes `chat_id`, a private chat's, `draft_id`, a whole number that isn't 0, of which "changes to drafts with the same identifier are animated", `rich_message`, and `can_stop` and `keep_on_stop`, and answers `true`. The draft is "a temporary 30-second preview": `sendRichMessage` persists the answer. `can_stop` shows a button that stops further drafts, whose press the bot is told of in an update, `stopped_message_generation`; `keep_on_stop` keeps the draft in the chat once it was pressed, until a short time has passed or the bot sends a message.
- An empty `allowed_updates` asks for every kind but `chat_member`, `message_reaction` and `message_reaction_count`, and one not given keeps the setting before. No pace of drafts is stated anywhere; the "one message per second" in a chat names messages.

Measured:

- **The Stop, pressed once by the maintainer:** an update with `stopped_message_generation` holding `chat`, its `id`, its names and `"type": "private"`, and the `draft_id` it was written under, with no `from` and no message; delivered to a poll that asks for `["message", "stopped_message_generation"]`. With `keep_on_stop: true` the text stayed in the chat until the bot's next message, 26 s later.
- **After the Stop, Telegram took a draft under the stopped number:** the bot itself has to write no more.
- **A draft's number:** 1, 2^31 - 1, 2^31, 2^53, 2^63 - 1 and -5 were taken; 0 was refused, `400 RANDOM_ID_INVALID`. The same draft sent again was taken, and so was a shorter one under the same number, and a plain draft under a rich draft's number, and a rich one after it.
- **A draft's bounds are a rich message's, each a 400:** 32,768 characters of text taken and 32,769 refused, `RICH_MESSAGE_TEXT_TOO_LONG`; 501 blocks, `RICH_MESSAGE_BLOCKS_TOO_MANY`; an empty `html`, `RICH_MESSAGE_HTML_INVALID`. A plain draft of 4,097 characters was `MESSAGE_TOO_LONG`. `<tg-thinking>` was taken.
- **The pace:** a draft a second was taken for 40 s, and for 184 s, 150 drafts, one call lost on the connection and none refused. Two a second were refused at the 39th, after 19.7 s: `429` with `parameters.retry_after: 5`. **A message sent at once after that 429 was taken,** and a draft and a message after the 5 s.
- A draft's call was answered in 0.2 to 0.35 s.
- **Two pollers:** while the probe polled once a second, the stack's poller said its 409 line once, and took the Stop's update afterwards, passing it over, as anything that wasn't a message then.
- **No address in a draft was fetched by Telegram's servers** within 30 s: a plain draft and a rich one, each with an address of its own on a logging server behind a tunnel, sent that morning by the probe that found a rich message's addresses unfetched ([ADR 0078](0078-an-answers-markdown-is-drawn-as-rich-html-that-actio-writes.md), "Measured", which counts the two among its sends).

The writer's time, `drawing.telegram_html`, on the maintainer's machine, the best of three: 1.6 ms of 2,000 characters of ordinary Markdown, 6.9 ms of 8,000 and 24.8 ms of 30,000; of open brackets alone, 31 ms of 4,000, 62 ms of 8,000 and 243 ms of 30,000. An answer of 30,000 characters written at 40 a second, drawn whole every second: 750 drafts, 9.5 s of drawing in 750 s. At the pace as built, a second and longer in proportion past 4,000 characters: 302 drafts and 2.25 s of drawing in those 750 s, and 21.8 s of 30,000 open brackets written as fast; written at 400 a second, 31 drafts in 75 s, 0.24 s of drawing, and 2.3 s of open brackets.
