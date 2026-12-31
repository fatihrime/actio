# A Telegram bot

An installation can have a Telegram bot: each private text message the bot is sent is a question, and several sent in a burst are one, answered by the default model of `config/models.toml` as a question in the page is, under the same limits, and the answer comes back as a message. See [ADR 0077](../adr/0077-a-telegram-chat-is-a-guest-whose-messages-are-fetched-by-the-apis-process.md).

## Make a bot, and give its token to Actio

1. In Telegram, write `/newbot` to [@BotFather](https://t.me/BotFather), Telegram's own bot for bots, and answer its two questions: the bot's name, and its username, which ends in `bot`. It answers with the bot's token, such as `1234567890:AA…`.
2. Put the token in `.env`, the file `make bootstrap` made:

    ```sh
    TELEGRAM_BOT_TOKEN=1234567890:AA…
    ```

3. Start the stack, `make up` or `make dev`. The API starts whether or not Telegram answers, and says in its log what goes wrong with it.
4. Open the bot by its link, `https://t.me/` and its username, such as `https://t.me/my_actio_bot`, check that the username Telegram shows is the one @BotFather gave, and write to it. Don't search for the bot's name: a search leads to strangers' bots of similar names, which can answer as if they were yours (seen on 2026-12-17).

**Whoever has the token is the bot:** they can read what people write to it, and answer in its name. Keep it in `.env` alone, which is never committed. If it got out, write `/revoke` to @BotFather: it makes a new token, and the old one stops working. Then put the new one in `.env`, and start the stack again.

Only one installation may use a token at a time: when two ask Telegram for the bot's messages, Telegram answers the newest request alone, and the one it refused says so in its log and asks again 30 seconds later: by the code the two then take turns, and a chat's messages are split between them, which was never run.

## Say whom the bot answers for

Put the name of the company or the service the bot answers for in `.env`, as it should stand in a sentence, "the assistant of Velora Cycles", 80 characters at the most. A name of several words is written in quotes: `make dev` reads `.env` with the shell, where a space would end the value.

```sh
ACTIO_CHANNELS_ANSWER_FOR="Velora Cycles"
```

Then start the stack again, `make up` or `make dev`. The bot's model is told that it is the AI assistant of Velora Cycles, and not a person, and is told to say so when it is asked who or what it is, and otherwise not to mention it. `/start` is answered "Hello! I'm the AI assistant of Velora Cycles: write a question, and I'll reply. …". Without a name, the model is told that it is the assistant of "this service", and the greeting names nobody. A name that is longer, or that holds a line break, a tab, a no-break space or another character that isn't a printable one, stops the API at its start, with a line that says what a name must be. See [ADR 0081](../adr/0081-a-channels-model-is-told-whom-it-answers-for-and-of-its-passages-in-a-chats-words.md).

## What it does

- **Each chat is a conversation of its own,** and each message in it a question, answered with the earlier ones of the conversation in mind. `/new` starts a new conversation; `/start`, which Telegram sends when someone opens the bot, is answered with a greeting, which names whom the bot answers for where `.env` says it (above).
- **Several messages sent in a burst get one answer.** The bot waits until the chat has been quiet for 2.5 seconds, 8 seconds after the first message at the most, and takes what was written by then, ten messages at the most, as one question, counted once. So the answer to a message sent alone begins 2.5 seconds after it too, and the chat shows nothing during the wait; a command is answered at once, and on its own. A message sent while an answer is being written is the next question. The two times are Actio's choice, and no setting. See [ADR 0085](../adr/0085-several-messages-a-chat-sends-in-a-burst-are-answered-as-one.md).
- **A question is answered from the installation's knowledge base,** where it has one: documents of its own, loaded from a folder with `make knowledge dir=FOLDER`, whose passages found for the question its model is shown, as passages of the help pages of whom the bot answers for. The model is told to answer from them in its own words, and to name neither a passage nor a number, `[1]`: a chat is sent no list of sources that a number could lead to. When the question can't be looked up there, the chat is told to try again in a moment. See [the knowledge base](knowledge-base.md).
- **The answer is shown while it is written,** about once a second, as Telegram's draft of a message, with a Stop button. Pressed, it stops the answer, and what was written is kept, as the message; an answer stopped before its first word says so. An app that shows no draft gets the answer whole, once it is written, and meanwhile the chat says that the bot is typing; so does an answer longer than 30,000 characters, from there on. See [ADR 0079](../adr/0079-a-telegram-answer-is-shown-while-it-is-written-and-its-stop-stops-it.md).
- **The answer's formatting is drawn,** as in the page: headings, bold, italics, struck text, code, code blocks with their language, lists, quotations, tables, dividers and links. What Telegram can't draw arrives as the model wrote it: math, a task list's boxes, and a tag the model wrote. A picture is a link to it, and a link to anything but a web page is its text with its address after it. An answer Telegram refuses to draw, as one of more than 500 blocks, arrives as the model wrote it, asterisks and all, and so does one with a list ten deep, or with tables of more than 10,000 cells. See [ADR 0078](../adr/0078-an-answers-markdown-is-drawn-as-rich-html-that-actio-writes.md).
- **A request for a person is recognised,** in English and in Turkish, by rules, never by a model: "I want to talk to a human", "get me a real person", "bir insanla görüşmek istiyorum", "canlı desteğe bağlayın", typed with Turkish letters or without them. It is answered in the request's language, by Actio and no model: it costs nothing, and isn't counted among a chat's messages in a short time. **What it is answered goes by whether anybody may take the chat over,** in the inbox ([below](#the-inbox-the-chats-that-asked-for-a-person)). Where an account of the installation may open it: "I've noted that you'd like a person. Someone may take over this chat, and you'll be told here if they do; I can't say when, or promise that anyone will. Until then, I'll go on answering your questions as well as I can." Where none may, that the chat can't be passed on to a person, that nobody else answers here, and that the bot goes on answering. The accounts are looked at anew at every request. The chat keeps the time of its first request, and what each said, for the inbox, and the bot answers its next messages as before, until a person of the installation takes the chat over there. A question of how the company is reached, or of whether the bot is a person, is answered by the model, as any question is, and so is a request in words the rules don't know. Where a question holds a word for a person, "someone", "your team", "yetkili", its model is told that it can't bring one into the chat, never to promise one, and to name the message that asks for one. See [ADR 0082](../adr/0082-a-chat-that-asks-for-a-person-is-recognised-by-rules-and-told-that-none-can-take-it-over.md) and [ADR 0090](../adr/0090-a-chat-that-asks-for-a-person-is-told-whether-one-may-take-it-over-and-its-model-is-told-the-words-that-ask-for-one.md).
- **A refusal is said in the page's words:** a usage limit reached, too many messages in a short time, or no model that can answer now. So is a failed answer's explanation, in a message of its own after what the model wrote.
- **Only text is read:** a photo, a voice note or a file is answered that only text can be read for now, several sent in a burst once.

## Who can write, and what it costs

**Anyone who finds the bot can write to it.** Each chat is a guest of its own, as someone who opens the page without an account is, on the guests' plan of `config/plans.toml`, with its usage limits: what a guest may ask, everyone who writes to the bot may ask too, each on their own. New chats count against a limit of their own, `ACTIO_LIMIT_GUESTS_PER_CHANNEL`, 30 an hour by default for the whole bot, and 30 a day with `compose.demo.yaml`: past it, a new person is told to try again later, and nothing of their message is kept. An installation that had set `ACTIO_LIMIT_GUESTS_PER_ADDRESS` for it before 25 December 2026 moves that number here. A chat that was let in stays a guest for as long as it goes on writing, so what the bot can cost grows with the chats it has: lower the limit, or the guests' plan, to spend less, and unset the token to end it.

**It makes the installation reachable from outside,** even when it runs on a laptop behind a router: nobody can open the page, but anyone can send its models questions through Telegram, and Telegram's servers carry every message and every answer.

## The inbox: the chats that asked for a person

The inbox is where a person of the installation finds the chats that asked for one, on Telegram and on WhatsApp alike, reads what was said in them, takes one over from the bot, answers in it, and hands it back: on a page of its own, `/inbox`, or by the five routes the page asks, for a program. As long as an account may open it, the bot tells a chat that asks for a person that someone may take it over, as above, whether or not anybody looks there; and nothing says that a new chat asked, so look from time to time. See [ADR 0086](../adr/0086-the-inbox-reads-the-chats-that-asked-for-a-person-for-an-account-whose-plan-allows-it.md), [ADR 0087](../adr/0087-a-chat-that-asked-for-a-person-is-taken-over-by-an-account-of-the-inbox-which-answers-in-it-and-hands-it-back.md) and [ADR 0088](../adr/0088-the-inbox-has-a-page-that-is-read-again-every-five-seconds-and-shows-what-was-written-as-plain-text.md).

**An account opens it when its plan has `inbox = true`** in `config/plans.toml`. In the file that comes with Actio that is `dev` alone, the plan that lets an account make API keys too, so an account on `dev` reads every chat that asked for a person, whoever wrote it, and may answer in it. Give it to the people who answer those chats, and give them a plan of their own where they need nothing else of `dev`:

```toml
[plans.desk]
title = "Desk"
session_credits = 100_000
week_credits = 600_000
answers_at_once = 3
documents = 20
inbox = true
```

Then start the stack again, and put the account on the plan with `make plan email=ada@example.com plan=desk`: it opens the inbox from its next request, and no longer once it is taken off the plan. A guest never opens it.

**On the page,** such an account finds a link, "Inbox", under the list of its conversations, above its usage. It comes and goes with the plan when the page next reads the usage: after an answer, or when you come back to the window.

- **`/inbox` lists the chats that asked,** the one that asked first at the top: each with its channel, when it asked, whether it waits for a person or who has it, you or another account, and the beginning of what it wrote to ask.
- **A chat opens at its newest lines,** each with who wrote it, "Person", "Assistant" or "Staff", and when. Every line is shown as it was written, as plain text: an answer of the assistant's with the marks of its Markdown.
- **"Take over" makes the chat yours,** and then there is a box to answer in: Enter sends, and Shift+Enter is a new line. On a phone or a tablet Enter is a new line, and "Send" sends. While an answer is being sent nothing sends again. One that was refused, or that nothing answered, stays in the box, and the page says why.
- **"Hand back" first looks whether the person wrote something new,** and holds if they did: read it, and press again. It asks nothing else, and tells the chat.
- **The page reads the list, or the chat that is open, again every five seconds** while its window is in view, and after everything you do in it: nothing says that a chat wrote but its own lines, so keep open the one you answer in. When it can't read, it says so, and reads again at "Try again", or when you come back to the window.

**For a program, two routes read,** with an account's session:

- `GET /api/inbox` lists the chats that asked, the one that asked first before the others, 100 at the most: each with its id in Actio, its channel, when it first asked, the first 200 characters of what it wrote to ask, since when somebody has it, `taken_at`, and whether that is you, `taken_by_you`;
- `GET /api/inbox/{chat_id}` says what was said in one of them, its newest 200 lines at the most: its questions, their answers, its requests for a person, and what it and whoever took it over wrote meanwhile, each by the `person`, the `assistant` or the `staff`. A chat that never asked for one is answered 404, as one that isn't there.

```sh
jar=$(mktemp)
curl --silent --output /dev/null --cookie-jar "$jar" --header 'Content-Type: application/json' \
  --data '{"email": "ada@example.com", "password": "a long password"}' \
  http://localhost:8080/api/session
curl --silent --write-out '\n' --cookie "$jar" http://localhost:8080/api/inbox
```

**Three more take a chat over, answer in it and hand it back,** here the chat whose `id` the list says:

```sh
chat=http://localhost:8080/api/inbox/01900000-0000-7000-8000-000000000001
curl --silent --write-out '\n' --cookie "$jar" --request POST "$chat/take-over"
curl --silent --write-out '\n' --cookie "$jar" --header 'Content-Type: application/json' \
  --data '{"text": "Good morning, this is the workshop. Which bike is it?"}' "$chat/lines"
curl --silent --write-out '\n' --cookie "$jar" --request POST "$chat/hand-back"
```

On the page and by the routes alike:

- **Taken over, the bot answers nothing in the chat.** What the person writes, a command such as `/new` and another request for a person among it, is kept for the inbox, as a line of the chat. An answer the bot was writing just then still arrives, and what the person writes shows in the inbox only once it has; a photo is still answered that only text can be read, and isn't shown in the inbox.
- **Only the account that took the chat answers in it,** a plain text a time, of 4,096 characters at the most, an emoji counted as two or more: it is sent as it is written, once. When the channel refuses it, as Telegram does once the person has blocked the bot, or can't take it for now, the answer says so, and nothing is kept. A request made twice, as the command run twice, sends the text twice.
- **Any account of the inbox hands the chat back,** so that no chat waits for somebody who is away. The bot answers again from the chat's next message on, in a new conversation: its model isn't shown what the two of you wrote. The chat leaves the list, and is there again once it asks for a person again. Nothing hands a chat back by itself: one that is forgotten is answered by nobody.
- **The chat is told of both,** in the language of its request, English or Turkish: "A person has taken over this chat and answers you from here on. The AI assistant doesn't answer until they hand the chat back.", and "The person has handed this chat back: the AI assistant answers again from here on. …". Where that can't be sent, the page says so, and a route's answer says `told: false`; the chat is taken over, or handed back, all the same.
- **A chat of another bot can't be answered:** after a change of the bot's token to another bot's, the chats of the one before can only be handed back.

No answer says who wrote: no name, no chat's id on Telegram, no phone number, and not which other account has a chat. The API's log says which account read, took over, answered in or handed back which chat, by their ids in Actio, and nothing of what was said.

## What is kept, and for how long

- **The conversations,** as a guest's are: a chat's questions and their answers, until 30 days after its last message, when the chat, its guest and its conversations are deleted together. Each message moves that day 30 days on.
- **A message until it is answered:** its text is kept while it waits, and then only as its question, or for the inbox (below). A message is taken in before Telegram is told it was had, so a restart loses none; one that came while the API was stopped is answered when it starts again, if that is within the 24 hours Telegram keeps it.
- **When a person was first asked for, and each message that asked for one,** whole, for as long as the chat is kept; and so is each text the chat wrote while a person had it, and each they answered, with the account that did. An account that may open the inbox reads them, but for which account answered. When the chat asked is forgotten once it is handed back.
- **Nothing of who wrote:** no name, and no phone number. The chat's id on Telegram is kept, to send the answers to, and is in no line of the log.

## What it doesn't do yet

- groups, files, voice notes, documents and the chat's tools;
- a chat linked to an account of the page, with its plan;
- a message sent while an answer is being written taken as part of that answer's question: it is the next one;
- after a crash between an answer's end and its sending, the answer may come twice;
- a typed `/stop`, for an app that shows no draft or no Stop button;
- a bot that knows whether a person will come: it says that someone may take the chat over where an account may open the inbox ([above](#the-inbox-the-chats-that-asked-for-a-person)), whether or not anybody looks at it.
