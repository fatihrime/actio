# A WhatsApp number

An installation can have a number on Meta's WhatsApp Business Platform, the Cloud API: each text a person sends the number is a question, and several sent in a burst are one, answered by the default model of `config/models.toml` as a question in the page is, under the same limits, and the answer goes back as a text. Meta delivers the messages to a webhook of the API's, `/api/channels/whatsapp/webhook`, so the installation has to be reachable from the internet at that path. See [ADR 0083](../adr/0083-a-whatsapp-chat-is-a-guest-whose-messages-meta-delivers-to-a-webhook.md).

**What was seen, and what wasn't.** Against Meta, on 2026-12-20, with a test number: the webhook's address was verified, messages were delivered and taken in, and each was marked read, with the typing indicator. No reply ever reached a phone: the maintainer's test account may not send until Meta has verified a business, and there is none to verify. The replies were seen at the stand-in for Meta below.

## Try it without Meta

`make whatsapp-stand-in` stands in for Meta on this machine. A line typed there is delivered to the stack's webhook as a made-up person's text, signed as Meta signs a delivery, and the texts and read receipts the API sends the number come to it in Meta's place, and are printed.

1. Put these five lines in `.env`, the file `make bootstrap` made. The first four are made up: the number's id is digits, and the other three anything.

    ```sh
    WHATSAPP_ACCESS_TOKEN=made-up-access-token
    WHATSAPP_PHONE_NUMBER_ID=123456789012345
    WHATSAPP_APP_SECRET=made-up-app-secret
    WHATSAPP_VERIFY_TOKEN=made-up-verify-token
    WHATSAPP_API_URL=http://host.docker.internal:8098
    ```

    The last line is for `make up`, whose API runs in a container. For `make dev`, whose API runs on this machine, it is:

    ```sh
    WHATSAPP_API_URL=http://127.0.0.1:8098
    ```

2. Start the stack again, `make up` or `make dev`. The API's log says at its start that the number's texts and read receipts go to the address in `ACTIO_WHATSAPP_API_URL`, and not to Meta.
3. Run `make whatsapp-stand-in`. It asks the webhook Meta's verification first, with the verify token, and says whether the channel is on there; then it waits for what you type.
4. Type a message and press Enter. It is delivered as a text from a made-up person, `15550142273`. The API waits 2.5 seconds for another before it answers, so lines typed closer together than that are one question ([below](#what-it-does)). Then a line says that the message was read, the last of them, and that an answer is being written, again every 20 seconds while it is, and then the answer is printed as the API sent it, WhatsApp's marks as they are written, `*bold*` with its asterisks; only a control character in it, such as the one an escape sequence begins with, is written as its code, so that nothing a model wrote steers the terminal.

- `make whatsapp-stand-in args="--from 15550142274"` writes as a second person, who is a second chat, with a conversation of its own.
- The answers come from the installation's knowledge base where it has one: `make knowledge dir=evals/retrieval/kb/velora` loads Velora Cycles' help pages ([the knowledge base](knowledge-base.md)).
- Ctrl-D ends the typing, and leaves the stand-in printing what arrives; Ctrl-C ends it. `args=--help` says the rest.

**What the stand-in is not:** it sends no status, so no message is ever said to have failed, and no picture, voice note or group's message; and it takes any access token that isn't empty, without checking it. Its answers to the API are written from Meta's documentation and from the one answer of a send that was seen.

**With `WHATSAPP_API_URL` set, nothing is asked of Meta,** and the access token goes to whatever listens at that address: a real token has no place in that `.env`. So the stand-in starts only where `WHATSAPP_API_URL` names its own port, 8098: without it, the stack would answer the made-up person through Meta, with whatever access token `.env` holds. **It reads `.env`, not the running stack:** a stack that wasn't started again since the line was put there still answers through Meta, and nothing the stand-in sees tells it so. The API's log says at each start when the address is set, `whatsapp: ACTIO_WHATSAPP_API_URL is set`: look for that line before the first message when `.env` holds a real number's settings. **A real number leaves `WHATSAPP_API_URL` unset.**

**The verify token goes to the address `--webhook` names,** in its query, as Meta's verification sends it: at the webhook's own path the API's access line leaves the query out, and at any other path of the stack it is written into the log.

On Docker Engine on Linux nothing of this was tried. There the API's container reaches the host at the address Docker gives `host.docker.internal`, where a server that listens on `127.0.0.1` alone may not be reached: under `make up` the stand-in would then need `args="--host 0.0.0.0"`, and whoever reaches its port reads the replies.

## A number at Meta

As it was walked on 2026-12-20, times in UTC, with a test number, up to the reply that never arrived:

1. Put the four settings in `.env`, the verify token made up and `WHATSAPP_API_URL` left unset, and start the stack, `make up`. `.env.example` says what each of the four is.
2. Give Meta an address with a valid TLS certificate that leads to the webhook alone: Meta's documentation says that a self-signed certificate isn't taken. A quick tunnel of Cloudflare's has one:

    ```sh
    cloudflared tunnel --no-autoupdate --url http://127.0.0.1:8097
    ```

    In front of the stack, a filter on port 8097 passes the webhook's path alone to it: Caddy, in the version the repository pins for its proxy, with this config in a file named `Caddyfile`.

    ```caddyfile
    {
    	auto_https off
    	admin off
    }
    :8097 {
    	@hook path /api/channels/whatsapp/webhook
    	handle @hook {
    		rewrite * /api/channels/whatsapp/webhook?{query}
    		reverse_proxy host.docker.internal:8080
    	}
    	handle {
    		respond 404
    	}
    }
    ```

    ```sh
    docker run --rm --publish 127.0.0.1:8097:8097 \
        --add-host host.docker.internal:host-gateway \
        --volume "$PWD/Caddyfile:/etc/caddy/Caddyfile:ro" caddy:2.11.9-alpine
    ```

    From outside, the page and `/api/models` were 404 through it. A quick tunnel's address is new at each start. The `rewrite` line was added after that day: Caddy matches a path with its dots resolved, its slashes merged and its case ignored, so that without the line four other spellings of the path, of a dozen tried, reached the API, which answered each 404; with it, whatever is passed on is asked at the webhook's path to the character, its query and its body as they came.

3. In the Meta app's dashboard, under WhatsApp, Configuration (for an app made by the use case "Connect with customers through WhatsApp": Use cases, Customize, Configuration, as read in Meta's documentation), give the callback address, `https://<the tunnel's host>/api/channels/whatsapp/webhook`, and the verify token, press "Verify and save", then subscribe the field `messages`. Meta's verification was answered at 12:08, and the API's log said `whatsapp: the webhook's address was verified`.
4. **That delivered nothing:** the WhatsApp Business account was subscribed to Meta's own dashboard app alone. Its id is in what Meta answers of the number, the entity of type `WABA`, and the same answer says of the account and the business whether they can send (`can_send_message`), and why not:

    ```sh
    curl -H "Authorization: Bearer <the access token>" \
        "https://graph.facebook.com/v27.0/<the number's id>?fields=health_status"
    ```

    One call subscribed the account to the installation's app, answered `{"success": true}` at 12:39; a `GET` of the same address lists the apps subscribed:

    ```sh
    curl -X POST -H "Authorization: Bearer <the access token>" \
        "https://graph.facebook.com/v27.0/<the WhatsApp Business account's id>/subscribed_apps"
    ```

5. Put your own phone number on the test number's list of recipients, on the dashboard's API Setup page, and open a chat with the test number.
6. Write to it. The first three messages, written at 12:41:00, 12:46:17 and 12:46:51, arrived together at 12:48:00 to 12:48:03, nine minutes after the subscription. The ticks turned blue, and the typing indicator showed.
7. **No reply reached the phone.** Meta took the text sent to the phone number, 200, and failed it seconds later by a status, code 131031, the account locked: Meta's screen said that a test messaging account may neither start conversations nor respond to customers until its business is verified. The API's log said `whatsapp: a message wasn't delivered (code 131031)`.

The access token the dashboard generates is a temporary one, which expires quickly, as Meta's "get started" page says: a system user's token is the one that lasts. That wasn't walked.

**Whatever stands in front of the installation,** a tunnel or another proxy, must pass the webhook's path alone: otherwise the page, the API and the gateway are reachable from the internet with it. **The verify token travels in the address's query,** where a tunnel or a proxy may write it down: it proves the address to Meta, and opens nothing.

## What it does

- **Each chat is a conversation of its own,** and each text in it a question, answered with the earlier ones of the conversation in mind. `/new` starts a new conversation.
- **Several messages sent in a burst get one answer,** as on Telegram: once the chat has been quiet for 2.5 seconds, 8 seconds after the first message at the most, what was written by then, ten messages at the most, is one question, counted once. So the answer to a message sent alone begins 2.5 seconds after it too, and nothing is shown or marked read during the wait ([ADR 0085](../adr/0085-several-messages-a-chat-sends-in-a-burst-are-answered-as-one.md)).
- **A question is answered from the installation's knowledge base,** where it has one, as a Telegram chat's is, its model told whom it answers for where `.env` says it ([say whom the bot answers for](telegram.md#say-whom-the-bot-answers-for)). See [the knowledge base](knowledge-base.md).
- **Every question answered is marked read,** by its last message, with the typing indicator, again every 20 seconds while its answer is written; Meta's documentation says that the messages before it are marked read with it. A question whose answer a restart cut short is marked by its first message when it is asked again. A person can't turn that off.
- **The answer's formatting is written in WhatsApp's own marks,** those its help page documents: `*bold*`, `_italic_`, `~struck~`, a backtick on each side of inline code and three of a code block, `- ` and `1. ` before a list's items, `> ` before a quotation. A heading is a bold line, a table a line a row with its cells between bars, and a link its text with its address after it in parentheses. A part of the answer that can't be written so arrives as the model wrote it, Markdown's asterisks and all, above all a list or another block longer than 3,500 characters ([ADR 0084](../adr/0084-an-answers-markdown-is-written-in-whatsapps-own-marks.md)).
- **There is no draft and no Stop:** the answer comes whole once it is written, in texts of 4,096 characters at the most.
- **A request for a person is recognised,** as on Telegram, and answered, where an account of the installation may open the inbox, that someone may take the chat over and that it is told if they do, and otherwise that nobody can ([ADR 0082](../adr/0082-a-chat-that-asks-for-a-person-is-recognised-by-rules-and-told-that-none-can-take-it-over.md); [ADR 0090](../adr/0090-a-chat-that-asks-for-a-person-is-told-whether-one-may-take-it-over-and-its-model-is-told-the-words-that-ask-for-one.md)). It is kept, with the chat, for [the inbox](telegram.md#the-inbox-the-chats-that-asked-for-a-person), the page at `/inbox`, with five routes for a program, where an account whose plan has `inbox = true` reads the chats that asked, Telegram's and WhatsApp's together, and what was said in them, never the person's phone number, and takes one over, answers in it and hands it back.
- **While a person has a chat, the bot answers nothing in it** ([ADR 0087](../adr/0087-a-chat-that-asked-for-a-person-is-taken-over-by-an-account-of-the-inbox-which-answers-in-it-and-hands-it-back.md)): what the chat writes is kept for the inbox, and isn't marked read. The person who took it answers in the inbox as in a Telegram chat, on the page or by its routes, which [the Telegram page shows](telegram.md#the-inbox-the-chats-that-asked-for-a-person). The chat is told, in the language of its request, that a person answers from here on, and, once it is handed back, that the AI assistant does again, in a new conversation. An answer goes as a text, as it is written, WhatsApp's marks in it as they stand.
- **Meta takes a person's answer only within 24 hours of the chat's last message,** as its documentation says. Later Meta refuses it at once, 409, and nothing is kept; or it takes the text and reports afterwards that it failed, which is one line in the API's log, with Meta's code, while the inbox shows the line as sent. Neither was seen against Meta. The two sentences are under the same rule: a chat taken over or handed back after that isn't told, which the page says, and the route's answer with `told: false`.
- **A refusal is said in the page's words,** as on Telegram: a usage limit reached, too many messages in a short time, or no model that can answer now.
- **Only text is read:** a picture or a voice note is answered that only text can be read. A group's message, a reaction and an edit are passed over, answered by nothing, and counted in the API's log.

## Who can write, and what it costs

**Each chat is a guest of its own,** as someone who opens the page without an account is, on the guests' plan of `config/plans.toml`, with its usage limits. New chats count against a limit of their own, `ACTIO_LIMIT_GUESTS_PER_CHANNEL`, apart from the Telegram bot's, 30 an hour by default for the whole number, and 30 a day with `compose.demo.yaml`: past it, a new person is told to try again later, and nothing of their message is kept. An installation that had set `ACTIO_LIMIT_GUESTS_PER_ADDRESS` for it before 25 December 2026 moves that number here. What the number can cost grows with its chats: lower the limit, or the guests' plan, to spend less, and unset one of the four settings to end it.

**The installation is reachable from the internet** at the webhook's path, for as long as the channel is on, and Meta's servers carry every message and every answer. A delivery is taken only once its signature fits, made with the Meta app's secret.

## What is kept, and for how long

- **The conversations,** as a guest's are: a chat's questions and their answers, until 30 days after its last message, when the chat, its guest and its conversations are deleted together.
- **The person's phone number, as the chat's id,** until 30 days after the chat's last message, to send the answers to; it is in no line of the log. Where Meta gives no phone number, the person's business-scoped user id is kept in its place.
- **A message until it is answered:** its text is kept while it waits, and then only as its question, or for the inbox (below). A message is kept before the webhook answers Meta, so a restart loses none; while the database is away the webhook answers 503, and Meta delivers it again.
- **When a person was first asked for, and each message that asked for one,** whole, for as long as the chat is kept; and so is each text the chat wrote while a person had it, and each they answered, with the account that did. An account that may open the inbox reads them, but for which account answered. When the chat asked is forgotten once it is handed back.

## What it doesn't do yet

- **what WhatsApp has no form or no escape for:** an asterisk that is to stay an asterisk is written as one, and so may be drawn as bold, emphasis inside a word may keep its asterisks, a code block that holds three backticks ends early, a table's cells aren't aligned, a nested list is lines further in, every heading is alike, and math and a task list's boxes are text. A code block inside a list or a quotation has the list's spaces, or the quotation's mark, before its further lines. In an answer longer than one text, a link written by a definition further down, `[the guide][1]`, stays as the model wrote it where the definition falls into another text, and its address isn't said. How WhatsApp draws any of its marks wasn't seen on a phone;
- **an answer Meta accepts and fails later is lost,** with a line in the log, and so is one to a number that isn't on a test number's list of recipients;
- **an answer after 24 hours without a message from the person:** Meta takes none, as its documentation says;
- **more than one process at the webhook:** one process answers it, and two behind one address could each make a new chat of the same person's first two messages, one of them lost;
- pictures, voice notes, groups, reactions, buttons, lists and templates;
- a message sent while an answer is being written taken as part of that answer's question: it is the next one;
- a chat linked to an account of the page;
- a bot that knows whether a person will come: it says that someone may take the chat over where an account may open [the inbox](telegram.md#the-inbox-the-chats-that-asked-for-a-person), whether or not anybody looks at it;
- after a crash between an answer's sending and its settling, the answer may come twice.
