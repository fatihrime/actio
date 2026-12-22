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

Only one installation may use a token at a time: when two ask Telegram for the bot's messages, Telegram answers the newest alone, and the other one says so in its log.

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
- **A request for a person is recognised,** in English and in Turkish, by rules, never by a model: "I want to talk to a human", "get me a real person", "bir insanla görüşmek istiyorum", "canlı desteğe bağlayın", typed with Turkish letters or without them. It is answered with one sentence, in the request's language, that the chat can't be passed on to a person and that the bot goes on answering, and no model is asked: it costs nothing, and isn't counted among a chat's messages in a short time. The chat keeps the time of its first request, and the bot answers its next messages as before. A question of how the company is reached, or of whether the bot is a person, is answered by the model, as any question is. See [ADR 0082](../adr/0082-a-chat-that-asks-for-a-person-is-recognised-by-rules-and-told-that-none-can-take-it-over.md).
- **A refusal is said in the page's words:** a usage limit reached, too many messages in a short time, or no model that can answer now. So is a failed answer's explanation, in a message of its own after what the model wrote.
- **Only text is read:** a photo, a voice note or a file is answered that only text can be read for now, several sent in a burst once.

## Who can write, and what it costs

**Anyone who finds the bot can write to it.** Each chat is a guest of its own, as someone who opens the page without an account is, on the guests' plan of `config/plans.toml`, with its usage limits: what a guest may ask, everyone who writes to the bot may ask too, each on their own. New chats count against the limit of new guests, `ACTIO_LIMIT_GUESTS_PER_ADDRESS`, 30 an hour by default: past it, a new person is told to try again later, and nothing of their message is kept. A chat that was let in stays a guest for as long as it goes on writing, so what the bot can cost grows with the chats it has: lower the limit, or the guests' plan, to spend less, and unset the token to end it.

**It makes the installation reachable from outside,** even when it runs on a laptop behind a router: nobody can open the page, but anyone can send its models questions through Telegram, and Telegram's servers carry every message and every answer.

## What is kept, and for how long

- **The conversations,** as a guest's are: a chat's questions and their answers, until 30 days after its last message, when the chat, its guest and its conversations are deleted together. Each message moves that day 30 days on.
- **A message until it is answered:** its text is kept while it waits, and then only as its question. A message is taken in before Telegram is told it was had, so a restart loses none; one that came while the API was stopped is answered when it starts again, if that is within the 24 hours Telegram keeps it.
- **When a person was first asked for,** on the chat's row, for as long as the chat is kept. The message that asked isn't kept once it was answered.
- **Nothing of who wrote:** no name, and no phone number. The chat's id on Telegram is kept, to send the answers to, and is in no line of the log.

## What it doesn't do yet

- groups, files, voice notes, documents and the chat's tools;
- a chat linked to an account of the page, with its plan;
- a message sent while an answer is being written taken as part of that answer's question: it is the next one;
- after a crash between an answer's end and its sending, the answer may come twice;
- a typed `/stop`, for an app that shows no draft or no Stop button;
- a person who takes a chat over: a request for one is answered that nobody can, and the bot goes on answering.
