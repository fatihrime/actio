# Getting started

There are two ways to run Actio on your machine. Both serve it at <http://localhost:8080>.

| | Just run it | Develop it |
|---|---|---|
| Commands | `make up` | `make bootstrap`, then `make dev` |
| In containers | Everything | Postgres, Valkey, SearXNG and Caddy |
| Native, with hot reload | Nothing | The API and the web app |
| Works on | macOS and Linux | macOS with Docker Desktop |
| You need | Docker, `make`, `openssl` | Also git, uv and pnpm 12 |

## Just run it

```sh
git clone https://github.com/fatihrime/actio.git && cd actio
make up
```

The first run builds the images, and pulls the others, which takes a few minutes; later runs take seconds. Among the others is SearXNG's, the chat's web search, about 100 MB: a program of its own, under the AGPL, run unmodified beside Actio, which asks DuckDuckGo, Google's custom search and Yahoo for the chat's model's queries, from your machine's address ([ADR 0070](adr/0070-the-chats-tool-that-searches-the-web-through-a-searxng-beside-actio.md)). When `make up` returns, every container reports healthy. Then open:

- <http://localhost:8080>: the chat. It needs a model to answer: see [Models](#models);
- <http://localhost:8080/api/docs>: the API's interactive documentation;
- <http://localhost:8080/api/healthz>: the API's health check;
- <http://localhost:8080/api/readyz>: whether the API can do its work. It says `ready` when the database is reachable and migrated and Valkey answers, and otherwise names what is missing. Under `make dev`, where the worker runs inside the API's process, it also says whether that worker works.

`make smoke` checks them from the command line, that a guest can start a session and is told the models and its usage limits, and that the developer gateway, under `/v1`, refuses a request without an API key. `make down` stops everything.

## Models

Actio runs its models on [Ollama](https://ollama.com), version 0.40 or newer, installed on your machine itself: not in a container, so it can use the graphics processor. Install it, start it, and download the model Actio offers by default (3.3 GB):

```sh
ollama pull qwen3.5:4b-q4_K_M
```

Documents need a second model, which turns their passages into vectors so that a passage is found by its meaning (1.2 GB):

```sh
ollama pull bge-m3
```

Without it, a document that is uploaded is read, and then `failed`, and the worker's log says why. An installation whose `config/models.toml` names no such model, under `[embeddings]`, keeps no documents at all ([ADR 0057](adr/0057-a-documents-passages-are-embedded-a-batch-a-job-and-compared-without-an-index.md)).

Then open <http://localhost:8080> and ask something. No account is needed: a first visit starts a guest session, which lasts a day.

- **The answer appears as it is written.** **Stop** ends an answer early and keeps what was written.
- **The model is loaded before you ask.** Ollama keeps a model in memory for five minutes after its last request, and loading it again takes a few seconds. So the page has Ollama load it as soon as the page opens, and again while you write a question, once a minute at most. Measured on a MacBook Pro (M1 Pro, 16 GB): the first word then came after 0.3 to 0.45 s, where it had taken 2 to 4 s. A question sent within a second or two of opening the page can find the model still loading, and waits for the rest of the load. A visit that asks nothing keeps the model in memory for those five minutes too ([ADR 0026](adr/0026-models-loaded-ahead-of-the-first-question.md)).
- **A question that follows an answer waits while the model reads that answer again.** Ollama keeps what a model has read, so that a next question costs only its own reading. Of the default model's last answer it can't: the prompt Ollama writes for Qwen 3.5 ends in an empty thought when no reasoning is asked for, and the same answer, sent back with the next question, has none before it, so what the server holds is not how the next prompt goes on. It reads the answer once more, about a quarter to a third of a second for each hundred tokens of it, and no answer before that one. The request for the conversation's title, which comes between its first and second questions, costs it nothing after a short first answer, as in 19 of 20 conversations measured on 2026-12-17; after a long one the first question is read again too. So is the conversation when another one's question came in between and the tools were offered, in 10 of 10, where without the tools it was in 0 of 10. Measured on the same MacBook Pro: the first word of a short question came 1.1 s after an answer of 359 tokens, and 3.3 s after one of 1,253, a first answer. With **Think before answering** it is the same, for the answer's words: a thought never goes back to the model. Ollama 0.40.16 does so, the newest release's source reads the same there, and nothing in a request changes it ([ADR 0007](adr/0007-local-models-through-ollamas-native-api.md), revisions of 2026-12-04 and 2026-12-17).
- **Ollama keeps earlier prompts in the machine's memory, beside the model,** so that a conversation it has read needn't be read again: some 100 to 200 MiB a conversation, up to 8,192 MiB by its model server's own default, whatever the model and its window, as read on Ollama 0.40.16, and all of it goes when the model is unloaded. On a MacBook Pro (M1 Pro, 16 GB) it came to 7,700 MiB or more 7 minutes after a load at the earliest, mostly under measurements, which ask more than a person does; on a day of 821 requests to the default model it held 8,190.6 MiB, in 40 prompts, on top of the model's own 3.3 GB. Actio can't set it: it is a setting of Ollama's own process, the variable `LLAMA_ARG_CACHE_RAM` in the environment Ollama is started in, in MiB, where `0` keeps nothing; `ollama serve --help` doesn't name it, and its model server's help does. On a machine short of memory lower it, as with `LLAMA_ARG_CACHE_RAM=1024`, and don't turn it off. Measured on 2026-12-26 with the default model, asked as Actio asks it: at 1,024 MiB each of 58 requests took from the server's memory exactly the tokens it took at 8,192; with `0`, the second question of a chat, which comes after the request for the conversation's title, read 1,162 tokens anew in 2.8 s, where it read 43 in 0.2 s ([ADR 0007](adr/0007-local-models-through-ollamas-native-api.md), revisions of 2026-12-17 and 2026-12-27).
- **Only Stop ends an answer.** Reloading the page, closing it or losing the connection doesn't: the answer is written to its end at the server, and is there when you come back: still arriving, if it isn't done yet, with Stop beside it. A second window that opens the conversation while the answer is being written shows it arriving too ([ADR 0022](adr/0022-turns-that-run-apart-from-their-request.md)). An answer you no longer want still counts against your usage limits unless you stop it.
- **Ollama writes one answer at a time.** A question asked while another answer is being written, in another conversation or by someone else on the same Actio, waits its turn: the page shows the question and says behind how many other answers it waits, "Waiting behind 1 other answer…", and the words come once the other answer is done. When several wait, the next answer is for whoever has had the least at that server: someone who asks one question isn't held up behind all of someone else's, and your own questions are answered in the order you asked them. So the number is how many answers end before yours as things stand, and it can go up when someone who has had less asks meanwhile. **Stop** ends one that waits too; it has written nothing then, and costs nothing ([ADR 0023](adr/0023-answers-that-wait-their-turn.md)).
- **Answers are formatted:** headings, tables, code in colour with a button to copy it, formulas, and diagrams. Try "derive the quadratic formula", or "draw a mermaid flowchart of making tea".
    - A link in an answer shows its address before it opens.
    - A picture an answer points at is not fetched, and HTML in an answer is shown as text. A model's words can come from anywhere, so they can't make your browser do things ([ADR 0016](adr/0016-answers-shown-as-markdown.md)).
- **The page stays at the newest words** while an answer is written. Scroll up to read, and it leaves you there; the arrow at the bottom takes you back.
- **Think before answering** has the model reason first, and shows its reasoning above the answer, folded away. A thought is written as an answer is, and counts as one: toward the longest an answer may be, 4,096 tokens for the default model, and toward your usage. The default model thinks at length: before the answers to thirty plain questions about 900 tokens, half a minute on the same MacBook Pro, and more than 2,048 four times. One of the thirty was all thought and no answer, a thought that didn't end by itself: the page says so, and the question can be asked again without the switch ([ADR 0013](adr/0013-the-models-on-offer-are-a-file.md), revision of 2026-12-04).
- **Use tools,** in the line under the box, lets the model look at the time, read a web page whose address it is given or finds, and search the web where the installation runs a search, as `make up` and `make dev` do. It is off at first: with it on, a conversation's first question waits about a second longer for its first word on the shipped local model, and a model may search the web for a question that didn't ask it to. Your browser remembers it for every conversation; it is there for a model that can call tools. An answer whose model used them says under it what they did: what it searched for and found, and which pages it read, each a link to its page, and what it couldn't search for or read. Each time the model is asked costs credits, as a question does: once for the question, and once more after each round of its tools, five times for one answer at the most. A conversation with documents answers from them, and uses no tools: the switch shows off there, and says so ([ADR 0072](adr/0072-the-page-has-a-switch-for-the-chats-tools.md)).
- **Where more than one model is on offer, the first button under the box says which one answers,** and opens a list of them to choose from. Your browser remembers the choice for every conversation, new or old, and after a reload; another browser starts at the installation's default. A model that can't answer right now says why in the list, and can be chosen all the same: the page then says what to do about it. Each answer then says which model wrote it, last in the line under it: "answered by" and the model's title, and where another model answered in place of the one you chose, which one that was, and why it didn't. The switch for reasoning is there for a model that can reason ([ADR 0032](adr/0032-the-reader-chooses-the-model-that-answers.md)).
- **Say whether an answer was good or bad** with the two thumbs under it; a press on the one that is filled takes it back. It is there again when you come back to the conversation, and is kept for whoever runs the installation, who reads it in its database. No answer changes for it: no model is told ([ADR 0100](adr/0100-whoever-reads-an-answer-can-say-that-it-was-good-or-bad.md), with the statement that reads it).
- **A conversation has an address,** `/c/…`, once its first question is sent: reload the page, or come back to it with the browser's Back button. **New chat** starts another.
- **Your conversations are listed beside the chat,** the one you continued last on top, each under its first question.
    - The pencil renames one, and the bin deletes it, after asking: there is no way back.
    - The box over them searches them, by the words of their messages and of their titles, each a whole word or the beginning of one: while it holds words, what was found stands in the list's place, with what you searched for marked. A press on it opens the conversation at the message that was found, with a line around that message. The cross in the box, or Escape, brings the list back ([ADR 0018](adr/0018-the-list-of-conversations-is-the-servers.md), revisions "a box over the list searches the conversations" and "a press on what was found leads to its message").
    - You can open another conversation while an answer is being written. The answer goes on, and its conversation shows it when you return: as it is written, if it isn't done yet.
    - Deleting a conversation stops the answer that is being written in it.
    - The button at the top left puts the list away. In a narrow window it brings the list up over the chat.
    - A guest's conversations last as long as the guest: a day.
- **Instructions,** under the list of conversations, is where you write once what you want of every answer, or what the model should know about you, such as "Always answer in Turkish.", up to 2,000 characters. Once saved, it is told to the model with every question you ask, in your earlier conversations too, and counts as part of each; an emptied box, saved, takes it away. Over the box you can choose a style too, a ready-made way of answering, "Concise", "Explanatory" or "Formal", which is told to the model before your own words; "Default" is none. A guest has them too, for a day, and keeps them by signing up ([ADR 0098](adr/0098-an-account-keeps-instructions-of-its-own-which-every-turn-of-the-page-tells-its-model.md); [ADR 0099](adr/0099-an-account-chooses-a-style-a-ready-made-way-of-answering-which-every-turn-of-the-page-tells-its-model.md)).
- **Sign up to keep them.** The account takes over what you did as a guest, and you are back where you were ([ADR 0019](adr/0019-accounts-in-the-one-screen.md)).
    - An account is an email address and a password of at least 10 characters. No email is sent, so the address isn't checked, and a forgotten password can't be reset by its owner.
    - **Log in** from another browser, or after logging out. What you started there as a guest comes along.
    - Your address in the header leads to your account: change the password, which logs every other browser out, or log out of this one or of all.
- **While the model is missing or Ollama isn't running, the page says so,** with the command above, and notices by itself when that changes.

`make smoke` notes a model whose server doesn't answer too. The API says it in more detail: with a session, `GET /api/models` lists each model as `ready`, `missing` from its server, or its server as `unreachable`.

The page is built on the API, which you can also use directly. To ask the model something from the command line, and watch the answer arrive piece by piece:

```sh
jar=$(mktemp)
curl --silent --write-out '\n' --cookie-jar "$jar" --request POST http://localhost:8080/api/session/guest
curl --no-buffer --cookie "$jar" --header 'Content-Type: application/json' \
  --data "{\"message\": {\"id\": \"$(uuidgen)\", \"parts\": [{\"type\": \"text\", \"text\": \"What is a derailleur?\"}]}}" \
  "http://localhost:8080/api/conversations/$(uuidgen)/turns"
```

The first command starts a guest session. The second starts a conversation, under an id made on the spot, and streams the answer as events. See [ADR 0014](adr/0014-turns-streamed-in-the-ai-sdks-format.md) for what they mean.

A question can bring documents of yours, and is then answered from them. In the chat, press the paper clip beside Send, "Attach files", and choose one or more: each is uploaded at once, its row above the box says when Actio has read it, and Send waits until every file is ready. A file waits an hour for its question, also while you look at another conversation, and one you take off, or leave with the page, is deleted ([ADR 0061](adr/0061-files-are-attached-to-a-question-in-its-box.md), [ADR 0096](adr/0096-the-files-of-a-question-not-yet-sent-are-kept-with-it-while-the-page-lives.md)). Once the question is sent, its files stand under it, and under its answer one line says how many passages of them the model was shown: open it for the list of them, each by its number, as the answer names it, its file, and its page and the headings above it, and open one of those for its text, as the model was shown it, while its file is there ([ADR 0063](adr/0063-a-passages-text-is-read-from-the-api-when-its-item-is-opened.md)). A number in the answer, as `[1]`, opens its passage there when you press it, or Enter on it, and the list says which passages the answer names ([ADR 0064](adr/0064-a-passages-number-in-an-answer-leads-to-its-passage.md)). A question that takes the place of one that got no answer, as a question asked after one that failed or was stopped before its first word, or whose model gave no answer, brings that one's files again ([ADR 0062](adr/0062-the-page-shows-the-files-a-question-brought-and-the-passages-its-answers-model-was-shown.md)), and so does the edit of a question: the box shows them above your question, and you can take each off there ([ADR 0094](adr/0094-the-files-a-question-brings-again-are-rows-of-its-box.md)). A program uploads a file and names it with a question through the API, and names it again itself where the page would. With the session above: upload a file, a PDF, a Word file or plain text, ask where it is until it says `ready`, and name it with the question:

```sh
printf '# Chain\n\nOil the chain every month with a dry lubricant.\n' > handbook.md
made=$(curl --silent --cookie "$jar" --header 'Document-Name: handbook.md' \
  --header 'Content-Type: application/octet-stream' --data-binary @handbook.md \
  http://localhost:8080/api/documents)
document=$(echo "$made" | sed -E 's/.*"id":"([^"]+)".*/\1/')
curl --silent --write-out '\n' --cookie "$jar" "http://localhost:8080/api/documents/$document"
curl --no-buffer --cookie "$jar" --header 'Content-Type: application/json' \
  --data "{\"message\": {\"id\": \"$(uuidgen)\", \"parts\": [{\"type\": \"text\", \"text\": \"How often do I oil the chain?\"}], \"documents\": [\"$document\"]}}" \
  "http://localhost:8080/api/conversations/$(uuidgen)/turns"
```

The file is the upload's body, as it is, and its name a header. The second-last command says the document's `state`: `waiting`, then `embedding`, then `ready`, a second or two after the upload of a short file. A question that names a document before it is `ready` is answered 409: send it again. The passages of the documents that best fit the question, by its meaning and by its words, six at the most, are shown to the model before the question, and so they are for every later question of the same branch of the conversation, which needs to name no document again. A later question is searched with the three questions before it too, so that "and its brakes?" finds the brakes of the bicycle the question before it named. The model is told to say which passages it used, by their numbers, as `[1]`. See [ADR 0058](adr/0058-a-turn-answers-from-the-documents-attached-on-its-branch.md).

Which passages those were is in the turn's record, `passages`, from the stream's first line on, and in the conversation's read, `GET /api/conversations/{id}`, under each answer's `metadata.turn`: each with its number, its document's id and name, its page in a PDF and the headings above it, never its text. The read says under each question the documents it brought, `metadata.documents`. See [ADR 0059](adr/0059-a-turns-record-says-the-passages-its-model-was-shown.md). A passage's text, as the model was shown it, is read by its document's id and its position, from 0, as the record names them, while the document is yours and there: `GET /api/documents/{id}/passages/{position}`, which answers 404 for a document deleted since. See [ADR 0063](adr/0063-a-passages-text-is-read-from-the-api-when-its-item-is-opened.md).

A document is kept while a conversation of yours holds it, one whose question brought it: deleting the last such conversation, `DELETE /api/conversations/{id}`, deletes the document too. One that no question has brought is deleted once an hour has passed since its upload, so send it with a question within the hour, or upload it again. `DELETE /api/documents/{id}` deletes one at any time. See [ADR 0060](adr/0060-a-document-goes-with-the-last-conversation-that-holds-it.md).

Which models are offered is in `config/models.toml`: the file explains itself. To offer another model, or one on LM Studio or any other server that speaks OpenAI's API, edit it and run `make up` or `make dev` again. A mistake in the file stops the API from starting, with a line that says what is wrong. See [ADR 0013](adr/0013-the-models-on-offer-are-a-file.md).

A server that writes several answers at the same time is told so in the same file, under its provider. Ollama started with `OLLAMA_NUM_PARALLEL=4`, for example:

```toml
[providers.ollama]
kind = "ollama"
answers_at_once = 4
```

Then four answers are written at once, and a fifth waits its turn. Left out, it is 1 for Ollama, and there is no limit for a server that speaks OpenAI's API, such as vLLM, which takes every answer as it comes. For LM Studio or llama.cpp's server, give the number of requests it was set to handle in parallel.

A provider may also say how long its server is given to begin an answer, `begins_within_seconds`. A server that hasn't begun by then counts as away, and the models that stand in for its model are asked (below). Left out, it is 90 seconds, which covers a model that the server has to load first; the example's cloud providers, below, say 30, but for the Gemini API's `gemini-3.6-flash`, which was seen to begin answers after more than a minute, and is given 120. A provider's time is its table's: models of one server that need different times go on two tables of it, at the same address with the same key, as the example has the Gemini API's. Each table counts its `answers_at_once` by itself, so two tables of a server that writes one answer at a time may send it two. On Ollama, a request that offers the model tools, as a coding agent's through the developer gateway does (below), isn't held to it: Ollama sends a call of a tool whole, once the model has written it, and nothing while it writes. The example's cloud providers send a call whole too, and are held to it: on 2026-12-08 the Gemini API's flash-lite said nothing for 12.7 seconds before a call of 5,415 tokens, so there the time to begin has to hold a whole call that comes with no word before it ([ADR 0028](adr/0028-a-model-names-those-that-stand-in-for-it.md), revision of 2026-12-08).

And how long it is given for a whole answer, `answers_within_seconds`, counted from the same moment. An answer the model is still writing then stops there: it is kept, and paid for, and the page says that it took the longest a single answer may take. A model that has written nothing by then counts as failing, and the models that stand in for it are asked. Left out, it is 300 seconds, in which an answer at the longest the default model may write, 4,096 tokens, needs more than 13.7 tokens a second, since loading the model and reading the conversation count too: on a machine that writes more slowly, raise it. On Ollama it is the only time a request that offers tools is given: to begin, and for the silence while the model writes a call, which took the shipped model from 10 seconds to over a minute and a half, where any other request is ended by 20 seconds of silence in the middle of its answer.

!!! note "On Linux"
    Ollama listens only on `127.0.0.1` by default, which containers can't reach, so with `make up` the model shows as `unreachable`. Ollama's `OLLAMA_HOST` setting changes where it listens: Docker's bridge address, usually `172.17.0.1`, is reachable from containers and not from your network. This follows Ollama's and Docker's documentation; this project's own Linux run, in CI, has no Ollama to try it with.

Groq and the Gemini API have free tiers, and speak OpenAI's API too. `config/examples/free-cloud/` is a pair of files that offer four of their models beside the one above, which stays the default, and that embed documents' passages with `bge-m3` on Ollama, as the shipped file does, so `ollama pull bge-m3` above is needed with them too:

1. Make a key for each, at <https://console.groq.com/keys> and <https://aistudio.google.com/apikey>, and put them in `.env` as `GROQ_API_KEY` and `GEMINI_API_KEY`.
2. Run `make preflight args="--models-file config/examples/free-cloud/models.toml"`, which needs uv, as `make dev` does: with Docker alone, go on to the next step. It says whether each key works, whether the example's models are offered to it, and what its account may use. It fails where the example states more than the provider's API states for your account, and names the figures no API states, which you read on the provider's page. Once the copies below are in place, `make preflight` alone reads the file Actio reads.
3. Have Actio read them, and run `make dev` or `make up` again:
    - under `make dev`, copy the two to a folder of your own, `config/local/`, which git leaves alone, and point `ACTIO_MODELS_FILE=config/local/models.toml` and `ACTIO_PLANS_FILE=config/local/plans.toml` at the copies in `.env`. Nothing tracked changes;
    - under `make up`, the containers read `config/models.toml` and `config/plans.toml`, so copy the two over those. That changes two tracked files, and the repository's own tests read `config/` as it is shipped: run them with the shipped pair back.

The page answers with the default model until you choose another, by its title, in the list that the first button under the box opens. `default` in your copy of `models.toml` decides which one a new browser starts with. Under its title, a row says what a question to that model would meet now, when anything is in its way: that it can't be reached or isn't downloaded yet, that it is at its provider's limit and for about how long, or that it keeps failing, and which model answers for now in its place, where one does. It is said as the list was read when the menu opened, and nothing else on the page waits for it. Each row of that list says under its title what the model costs, in credits a token, unless every model's cost reads the same there: the example prices its five models alike, so its rows say none until your copy of `plans.toml` prices one apart. `GET /api/models` lists them all, each with its price, and a turn's request may name one. Their comments say what each number is, and how each model is told whether to reason (`thinking_off`, `thinking_on`): Groq's models refuse to be told "none". The Gemini API's two are sent back the thought's signature each of their calls of a program's tools came with (`thought_signatures = true`): they refuse a call sent back without one. On the Gemini API's free tier, what is sent may be used to improve Google's products and be read by human reviewers, so nothing private goes through a free key. The page says of a model whose server is outside your installation that it runs there, before the first question and in its row of that list, and goes by the server's address: these providers' models are said to be outside, and the local one isn't. Where the address can't tell, as for a server of your own under a public name, or a proxy on your machine to a cloud, a provider's table says it with `outside = false` or `outside = true` ([ADR 0104](adr/0104-the-list-of-models-says-which-run-outside-the-installation-and-the-page-says-so.md)). What each provider was seen to do: [ADR 0027](adr/0027-cloud-models-through-their-openai-compatible-layers.md).

A model can name others of the file that are asked in its place, in order, when it can't answer before its first word: its server away, too busy or at a limit, or the request too large for it. In the example, Groq's larger model names Gemini 3.5 Flash-Lite, then the local model:

```toml
[models.groq-large]
# … its provider, model and limits, as before
then = ["gemini-lite", "standard"]
```

A question to it may then go to any of the three servers. It costs what it costs with the model it was asked of, and the API's log says which model answered. So does the page, under an answer that another model than the one asked wrote: the line of what the answer took ends with "answered by" and that model's title, "in place of" and the asked one's, and why that one didn't, such as "which couldn't be reached" or "which was at its provider's limit". That much is there as soon as the answer's first words come. Each model is asked once more first when its failure may be gone in a moment: at once when the connection to its server failed at once, as one that is refused does, and after the wait its server asked for when that is two seconds at most. A server that never answers the connection is not asked again. See [ADR 0028](adr/0028-a-model-names-those-that-stand-in-for-it.md).

A model may also say how many tokens its server takes from the account in a minute, `tokens_a_minute`, as the example's cloud models do for their free plans: 8,000 for Groq's, whose own window is 131,072 tokens, and 250,000 for the Gemini API's, whose own is 1,048,576. A model's room is the smaller of that and its window. A request larger than a model's room, by Actio's guess at its tokens, isn't sent to it while another model of the chain is ready and has room for it, and the API's log says which model was passed over, with the two numbers. When none has room, each is asked all the same: one whose provider said to wait (below) after those that have budget, or, when none has, after those whose provider didn't. When every one's provider said to wait, none is asked, and the question is refused for now. `GET /api/models` gives a model's room as its `context_window`, which the line under the chat's box divides by. See [ADR 0029](adr/0029-a-model-is-passed-over-for-a-request-too-large.md).

Beside it, a model may say how many requests its server takes in a minute and in a day, and how many tokens in a day: `requests_a_minute`, `requests_a_day` and `tokens_a_day`, as the example's cloud models do with their free plans' figures. Groq's are small: 10 requests a minute and 100 a day for each of its two models, as its free plan stood on 2026-12-15, where it had been 30 and 1,000 three weeks before. A question that offers the chat's tools may take five requests, so a day holds some eighteen such questions to one of them. With `tokens_a_minute`, these are the model's budget. Actio counts in Valkey what it sends to each model, its requests and their tokens, by the provider's own count once the answer is over, and keeps to nine tenths of each figure. A ready model that has nothing left of one for a request is asked after the models of the chain that have some, and the API's log says which model was asked last, for about how long it has none, and by which limit. When none of those with room for the request has any, the question is refused for now: the chat says so, and counts down how long to wait above the box, where the question is back. Sending stays open meanwhile, since a shorter question may be taken sooner, and nothing is sent by itself when the wait is over. A title is asked for again later. Two models of the file that are the same model on the same provider share one budget, and state the same figures. A model whose provider refused a request and said to wait longer than two seconds, as the Gemini API does once a minute's requests are spent, has no budget either, whatever the file states, until that wait is over, a day at the most; the log says when the provider said so, and when an answer of the model ended the wait before its time. See [ADR 0030](adr/0030-the-providers-budgets-are-counted.md).

A model of a chain that keeps failing is asked after the others for a while. Actio keeps, for each model on a provider, the outcome of its last tries: when half or more of them failed, five at the least in half an hour, because its server was away, too busy, at a limit or failing, or its answer broke off, the model is asked after the models of its chain that aren't failing, for 30 seconds. Then the next question tries it in its place again: if it answers, it is back; if it fails, it is asked last for a minute, then two, four, and five at the most. The API's log says when a model starts to fail, and when it is back. A request too large or refused, an answer cut at its time and a question that was stopped don't count against a model. A model with no stand-in is asked as ever, and nothing is refused for it. Each process learns it on its own, the API and the worker, and starts afresh when it restarts. See [ADR 0031](adr/0031-a-model-that-keeps-failing-is-asked-last.md).

## Usage limits

An answer costs credits, and everyone has only so many: per session, which opens with the first question and lasts five hours, and per week. At the default prices a credit is one token of an answer, and what the model reads costs a quarter of that.

| | A session | A week |
|---|---|---|
| A guest | 25,000 credits | 100,000 |
| An account | 100,000 | 600,000 |
| An account put on the plan `dev` (below) | 1,500,000 | 8,000,000 |

- **Under the list of conversations, a meter shows how much of each limit is used,** and when it resets, by your clock.
- **On the way to a limit you are told once:** when half of it is used, three quarters, and nine tenths.
- **An answer you stop costs what its model was sent to read and what it had written,** by Actio's guess, also when it is stopped before its first word. One stopped while it waits its turn, before its model was asked, costs nothing.
- **Near a limit, answers get shorter.** An answer is given only as much room as is left. One that had to stop for that says so.
- **At a limit, a question is refused.** The page says which limit was reached, when it resets, and counts down the time until then. Nothing is sent meanwhile. The question isn't stored: it is back in the box, to be sent later.
- **A guest may have two answers being written at once, and an account three,** in all their conversations together. One question more is refused, and says so: "2 answers are already being written for you, as many as your plan allows at once. Wait for one to finish, or stop one." The question is back in the box, and can be sent as soon as one of the answers has ended. An answer that waits for the model's server counts too.
- **A model that costs nothing can carry on.** Where the installation offers one, the page offers it at the limit, and that model answers until the limit resets. The default files offer none: see below.
- **The API says the same.** With the session from the commands above:

    ```sh
    curl --silent --write-out '\n' --cookie "$jar" http://localhost:8080/api/usage
    ```

    It answers with your plan, and for each limit how much is used and when it starts over. The page shows exactly this, and counts nothing itself ([ADR 0021](adr/0021-usage-limits-in-the-page.md)).

Prices, plans, how many answers each plan may have written at once, how many documents an account on it may keep, `documents`, whether it may open the inbox, `inbox`, the length of a session and the moment the week starts over are in `config/plans.toml`, which explains itself. Edit it and run `make up` or `make dev` again.

- Every model in `config/models.toml` needs a price there, or the API doesn't start, and says which model is missing one.
- A model priced at nothing is free: it uses up no credits and is never refused. Offer a small one beside the default, at `input = 0` and `output = 0`, and the page offers it by its title to whoever reaches a limit: "Use Local (free)". It answers until the limit starts over, and then the model you chose before answers again, or the default. Chosen in the list of models, it answers at a limit too; choosing another model there while it stands in puts the limit back in your way.
- A plan that names no limits limits nothing: on a machine that is yours alone, give accounts such a plan.

An account can be put on another plan of the file, of its own. A plan that neither `guests` nor `accounts` names in the file is given to no account by itself: the shipped one has `dev`, for an account that uses much more than a chat does, with four answers at once, API keys (below), and [the inbox](guides/telegram.md#the-inbox-the-chats-that-asked-for-a-person), by which it reads every chat of the installation's Telegram bot and WhatsApp number that asked for a person, and may take one over and answer in it. With the stack running, under `make up` or `make dev` alike:

```sh
make plan email=ada@example.com                    # say which plan the account is on
make plan email=ada@example.com plan=dev           # put it on dev
make plan email=ada@example.com args=--default     # back on the plan for accounts
```

Each says in one line which plan the account is on now, and after a change which it was on before. Under `make up` it runs in the API's container, with the plans file the container reads, and with the code the container was built from: after an update of the repository, run `make up` again first, since a container built before this command answers with the roles' usage line and "unrecognized arguments: plan …". Under `make dev` it runs beside the API, on the same database and plans file. Without `make`, that is `docker compose exec api python -m actio plan ada@example.com dev` and `./scripts/with-dev-env.sh uv run actio plan ada@example.com dev`. The change holds from the account's next question, with no restart, and what it has used in a session or a week that is still open is kept: put back on a smaller plan, an account that used more than that allows waits until the window starts over. A page that was told of a limit before the change says so until its wait is over, or until it is loaded again. An account whose plan the file no longer has gets the plan for accounts, and the API's log says so once.

What was used is kept in the database, in a ledger that only ever grows. See [ADR 0020](adr/0020-usage-limits-on-turns.md).

## API keys

An account can make API keys, for a program that works as that account. A key says which account it is, and on which plan, at `GET /api/key`, and at the developer gateway, under `/v1`, lists the models on offer and asks them questions, in the form OpenAI's API has, and asks them questions and counts a request's tokens in the form Anthropic's has, and asks them questions in the form of OpenAI's Responses API. Those are the routes that take a key, and a route that needs a session takes no key in its place ([ADR 0033](adr/0033-api-keys-kept-as-their-hashes.md), [ADR 0034](adr/0034-the-gateway-answers-in-openais-form.md), [ADR 0035](adr/0035-a-chat-completion-is-asked-as-a-turn-is.md), [ADR 0043](adr/0043-the-gateway-answers-in-anthropics-form-on-its-messages-paths.md), [ADR 0044](adr/0044-a-message-is-asked-as-a-chat-completion-is.md), [ADR 0052](adr/0052-a-response-is-asked-and-streamed-as-a-chat-completion-is.md)).

- **The account's plan has to allow them.** The shipped plans file lets an account on `dev` have 10 keys at once, and guests and the other accounts none: put the account on `dev` first, with `make plan` (above). `api_keys` in `config/plans.toml` says how many keys each plan allows.
- **A key is shown once,** when it is made: keep it as you keep a password. Actio keeps only its hash, and lists a key by its first twelve characters, its prefix: `act_` and eight more.
- **A key works until it is revoked,** and only while its account is on a plan that allows keys: taken off `dev`, the account has its keys refused until it is put back. A change of password and logging out everywhere leave the keys as they are.

In the page, logged in to the account: open the account's place, by its address at the top right, and find **API keys**, last, which says how many keys the plan allows. Give a key a name, type the account's password, and press **Make a key**: a browser left logged in isn't enough to make one, and each making counts as a password attempt, as a login does, ten an hour by default. The key is shown once, whole, with all of it selected: press **Copy**, or copy it with your keyboard, and then **Done**. Where the browser gives the page no clipboard, as at a plain http address other than `localhost`, **Copy** says so, and leaves the key selected for your keyboard. The list under it names each key by its name and its prefix, `act_…`, and says when it was made, when it was last used and what it has spent, "Spent 9 credits in 2 counted requests": a request that was refused, or whose model failed, cost nothing and isn't counted, but for the three failures a program can bring about, which are counted (see "A program's own tools", below). **Revoke** asks first, and revokes it. Once the account has revoked a key, **Revoked keys**, last, shows the keys it revoked, the one revoked last first, each with when it was revoked and what it had spent: the 50 revoked last at the most, and it says when there are more.

From a shell, with the stack running: sign up, put the account on `dev`, and make a key, with the account's password. For an account that is there already, log in instead, with the same body sent to `POST /api/session`.

```sh
jar=$(mktemp)
curl --silent --write-out '\n' --cookie-jar "$jar" --header 'Content-Type: application/json' \
  --data '{"email": "ada@example.com", "password": "a long password"}' \
  http://localhost:8080/api/account
make plan email=ada@example.com plan=dev
made=$(curl --silent --cookie "$jar" --header 'Content-Type: application/json' \
  --data '{"name": "My script", "password": "a long password"}' http://localhost:8080/api/keys)
echo "$made"
key=$(echo "$made" | sed -E 's/.*"key":"([^"]+)".*/\1/')
id=$(echo "$made" | sed -E 's/.*"id":"([^"]+)".*/\1/')
```

The answer holds the whole key, `key`, beside its `id`, `name` and `prefix`, and no other answer ever will. A wrong password is answered 403, "The password is wrong.", and makes nothing; past the account's password attempts, logins and changes of the password included, the answer is 429, with how long to wait ([ADR 0033](adr/0033-api-keys-kept-as-their-hashes.md), revision "making a key asks for the account's password, and the password's attempts pace it"). A program sends the key in either of two headers:

```sh
curl --silent --write-out '\n' --header "Authorization: Bearer $key" http://localhost:8080/api/key
curl --silent --write-out '\n' --header "x-api-key: $key" http://localhost:8080/api/key
```

Each says which key it is, whose, on which plan, and under `limits` what that plan lets the key ask of the developer gateway: `requests_a_minute`, its pace, and `answers_at_once`, how many it may have under way, each `null` where the plan sets no such limit (see "A question, as OpenAI's API answers one", below). Without a key, with one that is mistyped or revoked, or with two different ones, the answer is 401; when the account's plan allows no keys, 403. The account's keys, with how many its plan allows, and revoking one:

```sh
curl --silent --write-out '\n' --cookie "$jar" http://localhost:8080/api/keys
curl --silent --cookie "$jar" --request DELETE "http://localhost:8080/api/keys/$id"
```

Each key in the list says what it has spent, `spent`: its chat completions', messages' and responses' cost, in credits as the usage limits count them, and how many of them were counted. A request that was refused, or whose model failed, cost nothing and isn't among them, but for a call required and not made, an answer the provider refused for the model's use of tools, and a call of a tool by a model that was offered none, which are counted for what the model wrote. `GET /api/key` says the same of the key it is asked with ([ADR 0041](adr/0041-what-a-key-spent-is-kept-on-its-row-and-the-ledger-names-the-key-that-asked.md)). The API's log says which key a chat completion was asked with, by the key's `id`, for each one that got past its key's own limits, also one that then failed and cost nothing: under `make up`, `docker compose logs api | grep "asked with the API key"`. Once the key is revoked, it is answered 401, as a key that never was. The list goes on saying it, apart from the others, under `revoked`, the one revoked last first, with what it had spent and when it was revoked: a chat completion that was under way when it was revoked is added once it ends ([ADR 0042](adr/0042-a-revoked-keys-row-is-kept-without-its-hash.md)). It lists 50 of them at the most, and `more_revoked` says whether you have revoked more.

In a browser that is logged in to Actio, <http://localhost:8080/api/docs> does the same. **POST /api/keys**, under *keys*, then *Try it out*, the account's password in the body beside the key's name, and *Execute*, makes a key with the browser's session, and shows it this once. **Authorize**, at the top of the page, takes the key in either of its two boxes, and **GET /api/key** then sends it.

### The models, as OpenAI's API lists them

With a key that works, made again if you revoked the one above, the developer gateway lists the models on offer, by the names a request asks for them by, in the models file's order, as OpenAI's API lists its own; and one of them by its name:

```sh
curl --silent --write-out '\n' --header "Authorization: Bearer $key" http://localhost:8080/v1/models
curl --silent --write-out '\n' --header "Authorization: Bearer $key" http://localhost:8080/v1/models/standard
```

Each model is `{"id": "standard", "object": "model", "created": 0, "owned_by": "actio"}`: `created` is always 0, since nothing keeps when a model was made. The list doesn't say whether a model can answer right now, and asks no model's server: `GET /api/models` says that. Every error under `/v1/` is OpenAI's, `{"error": {"message": …, "type": …, "param": …, "code": …}}`: a key that is missing or isn't known is 401 with `"code": "invalid_api_key"`, a plan that allows no keys 403, and a model nobody offers 404 with `"code": "model_not_found"`. So OpenAI's own SDKs read it, here the Python one, the `openai` package, with your key where `act_…` stands:

```python
from openai import OpenAI

client = OpenAI(api_key="act_…", base_url="http://localhost:8080/v1")
print([model.id for model in client.models.list()])
print(client.models.retrieve("standard"))
```

A refusal is the SDK's own exception for its status, `AuthenticationError`, `PermissionDeniedError` or `NotFoundError`, with the words and the `code` above.

### A question, as OpenAI's API answers one

With the same key, `POST /v1/chat/completions` answers a conversation's messages with one answer, a chat completion, whole or streamed, as OpenAI's API gives one. Aider, and the command-line tools of Continue and of Cline, three coding agents that speak that API, can be run on it: see [Coding agents](guides/coding-agents.md#aider). It is asked as a question in the chat is: of the model named, or of one that stands in for it, at the named model's price, out of the usage limits of the key's account, which an answer says in its headers once the request's credits are held, and `GET /api/usage` with the account's session ([ADR 0035](adr/0035-a-chat-completion-is-asked-as-a-turn-is.md)):

```sh
curl --silent --write-out '\n' --header "Authorization: Bearer $key" --header 'Content-Type: application/json' \
  --data '{"model": "standard", "messages": [{"role": "user", "content": "Name a bike part."}]}' \
  http://localhost:8080/v1/chat/completions
```

The answer is `{"id": "chatcmpl-…", "object": "chat.completion", "created": …, "model": "standard", "choices": [{"index": 0, "message": {"role": "assistant", "content": "…"}, "logprobs": null, "finish_reason": "stop"}], "usage": {…}}`:

- **`model`** names the model that wrote the answer: the one asked, or one that stood in for it;
- **`usage`** says the tokens counted for it, which its credits were counted by;
- **what the model thought,** when it was asked to reason (`reasoning_effort`, any level but `none`) and can, is the message's `reasoning`, beside `content`;
- **`finish_reason`** is `stop`, `tool_calls` when the model called a program's tools (below), or `length` for an answer that was cut, at its longest, at the end of the model's window or at its server's time.

The messages go to the model in the order they are sent, `system`, `developer`, `user`, `assistant` and `tool`, but for the instructions, `system` and `developer`: wherever they stand, the model is sent them as one message, before the conversation, in their order, so that a Gemini model, which of several reads the last alone, reads them all ([ADR 0047](adr/0047-a-requests-instructions-reach-its-model-as-one-before-the-conversation.md)). Nothing is kept of the messages, nor of the answer: only what it cost. With the SDK:

```python
answer = client.chat.completions.create(
    model="standard", messages=[{"role": "user", "content": "Name a bike part."}]
)
print(answer.choices[0].message.content, answer.usage)
```

With `"stream": true` the answer comes as it is written, as OpenAI's API streams one: server-sent events, each a chunk of it on a `data:` line, the first with the role, then one for each piece the model writes, `delta.content` for its words and `delta.reasoning` for what it thinks, then one with its `finish_reason`, and `data: [DONE]` last ([ADR 0036](adr/0036-a-chat-completion-is-streamed-from-its-first-piece.md)). `curl -N` shows each as it comes:

```sh
curl -N --silent --header "Authorization: Bearer $key" --header 'Content-Type: application/json' \
  --data '{"model": "standard", "stream": true, "stream_options": {"include_usage": true},
           "messages": [{"role": "user", "content": "Name three bike parts."}]}' \
  http://localhost:8080/v1/chat/completions
```

`"stream_options": {"include_usage": true}` asks for one more chunk after the last, with no choice and the tokens counted, and has every chunk say `usage`, `null`; without it, no chunk says `usage`. With the SDK:

```python
stream = client.chat.completions.create(
    model="standard",
    messages=[{"role": "user", "content": "Name three bike parts."}],
    stream=True,
    stream_options={"include_usage": True},
)
for chunk in stream:
    if chunk.choices:
        print(chunk.choices[0].delta.content or "", end="", flush=True)
    elif chunk.usage:
        print("\n", chunk.usage)
```

A stream begins with the model's first piece. Until then, a refusal or a model that can't answer is a status, as for a whole answer, and the SDK raises its error for it. After it, what goes wrong is the stream's last event, OpenAI's error, with no `[DONE]` after it, which the SDK raises as its `APIError`, with no status.

- **Not done yet, and refused with a 400 that names the member as its `param`:** more than one answer (`n`), an answer in JSON's form (`response_format`), the chance of each token (`logprobs`), audio, and a message that isn't text. Any other member, such as `user` or `metadata`, is passed over.
- **A body that isn't of the expected form** is a 400 too, which names where the first thing wrong is, such as `messages[0].content`.
- **A key that asks too fast:** a plan may say how many chat completions one key of an account on it may ask for in a minute, `key_requests_a_minute` in `config/plans.toml`, from 1 to 600; the shipped file gives `dev` 60. That many at once, and then one more every 60/N seconds; each key has its own, and a plan that says none sets no such limit ([ADR 0039](adr/0039-a-key-asks-the-gateway-only-so-often-as-its-plan-says.md)). Every request of the right form for a model on offer counts, answered or not; one refused for its form, for a member that isn't taken here or for its model's name doesn't. A key's messages, `POST /v1/messages`, and its responses, `POST /v1/responses`, count with its chat completions, here and for the number under way below. One more is a 429 with `"code": "rate_limit_exceeded"`, a `Retry-After` of a minute at most, in whole seconds, and `retry-after-ms`, the same wait in milliseconds, which says `This key asks faster than the plan of its account, "Developer", allows: 60 chat completions a minute. Try again in 1 second.`, and asks nothing of a model. OpenAI's SDKs wait it out by themselves, by `retry-after-ms` first, and try again, twice more at most as they ship. A program needn't wait to be refused to know where it stands: with a plan that sets a pace, every answer from the request's take of the pace on, the 429 above, any other refusal or failure after it, a whole answer and a stream, says what that take left, in the headers OpenAI's API says a pace of requests in: `x-ratelimit-limit-requests`, the plan's number, `x-ratelimit-remaining-requests`, how many more may be asked right away, and `x-ratelimit-reset-requests`, how long from that request until the key may ask that many again, such as `3s` or `1m0s` ([ADR 0048](adr/0048-a-keys-pace-is-said-in-the-headers-of-its-answers.md)). A refusal before the take, for the body's form, a member that isn't taken here or the model's name, says none of them. The SDK doesn't read them itself: `client.chat.completions.with_raw_response.create(…)` gives the response, whose `headers` have them, beside `parse()`, the chat completion. `GET /api/key` says the plan's number for the key, as `limits.requests_a_minute`.
- **A key with too many under way:** a plan may also say how many chat completions one key may have under way at the same time, `key_answers_at_once`, a whole number of 1 or more; the shipped file gives `dev` 4. Each key has its own, and a plan that says none sets no such limit ([ADR 0040](adr/0040-a-key-has-only-so-many-chat-completions-under-way-at-once.md)). A request takes its place right after its pace, and gives it back once it is answered, before its answer, or a stream's `[DONE]`, is sent: a program that asks again the moment it has its answer is let in. One more is a 429 with `"code": "rate_limit_exceeded"` and no `Retry-After`, since nobody knows when an answer ends, which says `This key asks for more chat completions at once than the plan of its account, "Developer", allows: 4. Wait for one to finish.`, and asks nothing of a model. No header says this number: `GET /api/key` does, as `limits.answers_at_once`. OpenAI's SDKs try it again after a pause of their own, half a second and then a second, twice more at most as they ship; each try counts against the key's pace.
- **The account's usage, on every answer:** from the moment a request's credits are held, its answer says where the account stands, in headers of Actio's own, which a message's answers say by the same names ([ADR 0049](adr/0049-an-accounts-usage-is-said-in-the-headers-of-the-gateways-answers.md)). For each window of the plan, `session` and `week`: `x-usage-session-limit`, the credits it allows; `x-usage-session-remaining`, how many a new request could still hold, once what is used and what is held for answers being written are taken off; and `x-usage-session-reset`, the moment it starts over, in RFC 3339 and UTC, at whole seconds rounded up, such as `2026-12-06T20:04:05Z`, left out while no session is open; and `x-usage-week-limit`, `x-usage-week-remaining` and `x-usage-week-reset`. A window the plan doesn't have isn't said. And `x-usage-cost`, the credits the request was counted for, `0` for one that cost nothing, on an answer whose request had ended by the time it was sent: a whole answer, a stream that ended without a piece, and a failure, the three counted ones with what they were counted for, and a request the server halted because it is stopping, with `0`. A stream says the windows at its start, with what is held for its answer still in, and no cost: its last chunks say its tokens when it is asked with `stream_options.include_usage`. A usage limit's refusal says the windows as they stand, and no cost. A refusal before the credits are held, for the key, the body, the model's name, the pace, the number under way, a model that can't, or for now, says none of them. They are credits, by a session of hours and a week, and no header of tokens is said; no header says that a share of a window was passed, as the page does. The SDK doesn't read them itself: `client.chat.completions.with_raw_response.create(…)` gives them in its `headers`.
- **A usage limit reached** is a 429 with `"code": "insufficient_quota"` and `x-should-retry: false`, which OpenAI's SDKs heed: they don't ask again. **A request its model can't take right now,** nor any model that stands in for it, a limit of their providers being reached, is a 429 with `"code": "rate_limit_exceeded"` and a `Retry-After`, which the SDKs wait out by themselves when it is short: up to a minute in JavaScript's, and two in Python's. Past two minutes it carries `x-should-retry: false` too, and neither tries it again; between one and two, JavaScript's still tries it twice more after short pauses of its own, and is refused each time.
- **A model that can't answer** is a 503, one whose answer broke off a 502, and one that took too long a 504: in a stream that has begun, the same error is its last event. None of them costs anything, but for three 502s a program can bring about: a call required and not made, an answer the provider refused for what the model did with the tools, and a call of a tool by a model that was offered none, by no `tools` or by `tool_choice` `"none"`, which is the 502 "The model's server failed.". What the model wrote for those is counted, which the error says, and the 502 carries `x-should-retry: false` (see "A program's own tools", below).
- **The server itself:** a mistake of Actio's own is a 500 that says "Something went wrong on the server. Its log says what happened.", and the API's log has it, with its trace. And while the API doesn't answer, as when it starts again, the proxy in front of it answers 502, "The server isn't answering right now. Try again in a moment.", and to a request that hadn't all arrived after two minutes 504, "This request took too long to arrive. Send it again." All three are OpenAI's error, with the `type` `server_error`, and an SDK tries each twice more by itself.
- **A request's id, on every answer:** every answer under `/v1/`, an error or not, a stream's included, names its request by an id: in `x-request-id`, which OpenAI's SDKs read, an error's `request_id` in Python, `requestID` in JavaScript, and a result's `_request_id`; and on `/v1/messages` and below it in `request-id`, which Anthropic's read (below) ([ADR 0050](adr/0050-a-request-under-v1-is-named-by-one-id-in-its-answers-and-in-the-log.md)). The API's log names the request by the same id: its own lines about it say `request <id>: …`, and the web server's line of each request, which it writes at the log's default level, `info`, ends ` request <id>`. Give it to whoever looks into what happened. A chat completion's `id` ends with it too, after `chatcmpl-`. The proxy's own 413, 502 and 504 name no request.
- **A program that closes its connection** before the answer is whole stops the model, streamed or not: what it was sent to read and what it had written are counted, also before its first word.
- **OpenAI's SDKs' `stream()` helpers,** which make one answer of a stream's chunks, make two things of their own of it, with any server. Of a thought, JavaScript's `finalChatCompletion()` gives the message's `reasoning` as its last piece alone, where Python's helper has all of it, as the chunks' `delta.reasoning` do: a program that wants the whole thought reads it from the chunks. Of an answer cut for its length, Python's helper gives the words whole in its events, and then raises `LengthFinishReasonError`, with tools or without: at `get_final_completion()`, after every event, `content.done` among them, or, when a tool of the request is marked `strict`, already while the events are read, at the last chunk. A program that reads a cut answer by it takes the words from the events, or from the error's `completion`. `create(stream=True)` raises nothing, and its last chunk says `length`. JavaScript's `finalChatCompletion()` gives the answer with `finish_reason` `length`, and throws its own `LengthFinishReasonError` only when a tool of the request is marked `strict`.

### A program's own tools

A program may offer the model tools of its own, and the model may call them: the answer holds the calls, and the program runs each tool itself, and sends back what it returned in its next request. Actio passes the tools on, and runs none ([ADR 0037](adr/0037-a-chat-completions-model-may-call-its-programs-tools.md)):

```python
weather = {
    "type": "function",
    "function": {
        "name": "get_weather",
        "description": "The weather in a city, now.",
        "parameters": {
            "type": "object",
            "properties": {"city": {"type": "string"}},
            "required": ["city"],
        },
    },
}
messages = [{"role": "user", "content": "What is the weather in Izmir?"}]
answer = client.chat.completions.create(model="standard", messages=messages, tools=[weather])
called = answer.choices[0].message
for call in called.tool_calls or []:
    print(call.id, call.function.name, call.function.arguments)  # … get_weather {"city":"Izmir"}
```

An answer that calls tools says `"finish_reason": "tool_calls"`, and its `content` may be empty. The loop's next request sends that answer back as it came, and after it the result of each call, by the call's id:

```python
messages += [called] + [
    {"role": "tool", "tool_call_id": call.id, "content": "Sunny, 18 degrees."}
    for call in called.tool_calls or []
]
answer = client.chat.completions.create(model="standard", messages=messages, tools=[weather])
print(answer.choices[0].message.content)
```

- **Streamed,** each call comes whole, in a chunk of its own, `delta.tool_calls`, never in fragments, and the SDK's `stream()` helper gives the final message with the calls. A model on Ollama writes a call whole before any of it is sent, so nothing is sent while the call is written, not even a line that keeps the connection open, before the stream's first piece or after it: as long as the call takes, which for a long one took the shipped model over a minute and a half, up to the server's time for a whole answer (`answers_within_seconds`, above). A program whose own limit for a silent stream is shorter hangs up first. Groq's models and the Gemini API's were seen to write a call whole too, with nothing sent for 2 to 13 seconds before it. The same holds for a message's stream and a response's (below).
- **`tool_choice`:** `"auto"`, or left out, lets the model decide; `"none"` shows it no tools at all; `"required"`, or one tool by its name, `{"type": "function", "function": {"name": "get_weather"}}`, asks for a call, and with a tool named a call of another is dropped. With a call required nothing of the answer comes before the call, streamed or not: what the model thought and wrote before it comes with it. An answer without it is a 502 with `"param": "tool_choice"`, as a status, streamed too. A model on Ollama can't be told so, and may answer in words all the same, which is that 502. A provider may refuse such an answer itself, as Groq does, at the end of the model's stream: then the request is the same 502, with `"param": "tool_choice"`, and nothing of that answer is given either. Either way, what the model wrote is counted against the key's account all the same, as the answer would have been, and the error says so: "What the model wrote was counted against this key's account." It carries `x-should-retry: false`, so OpenAI's SDKs don't send it again by themselves: each try would be counted again ([ADR 0037](adr/0037-a-chat-completions-model-may-call-its-programs-tools.md), revision "an answer its sender can make fail is counted").
- **A model that was shown no tools,** `tools` left out or `tool_choice` `"none"`, and calls one all the same, as a question's words or earlier calls among the messages can have it do, fails the request: the 502 "The model's server failed.", as a status, or as the last event of a stream that had begun. What the model wrote is counted against the key's account here too, the call by Actio's guess, and the error says so and carries `x-should-retry: false` (the same record, revision "at the gateway too, a call by a model that was offered no tools is counted").
- **`parallel_tool_calls: false`** keeps the model's first call alone.
- **A model that can't call tools,** as Ollama says of one, is refused them, a 400 with `"param": "tools"`, unless one that stands in for it can.
- **A call of a Gemini model's** carries the signature of the model's thought beside its function, `"extra_content": {"google": {"thought_signature": "…"}}`, whole and streamed, which goes back with the call as it came: handing the SDK's own message back, as above, does that, and so do its `model_dump()` and the final message of its `stream()` helper. Without it the Gemini API refuses the call sent back. An answer's first call that comes back without one, as another model of the chain made it, or from a program that dropped it, is sent on to a model that wants one with the stand-in Google documents ([ADR 0038](adr/0038-a-thoughts-signature-travels-with-its-call.md)).
- **Not done:** nothing checks the arguments against the tool's schema, `strict` included; and OpenAI's older `functions` and `function_call`, and the role `function`, are refused, with what to send instead.

### A request's tokens, as Anthropic's API counts them

With the same key, `POST /v1/messages/count_tokens` says how many tokens a request's messages and instructions are, in the form Anthropic's Messages API has. Anthropic's own SDKs read it, given the installation's address as their base, which they add `/v1/messages/count_tokens` to themselves: `client.messages.count_tokens(…)` in Python, `client.messages.countTokens(…)` in JavaScript ([ADR 0043](adr/0043-the-gateway-answers-in-anthropics-form-on-its-messages-paths.md)). With your key where `act_…` stands:

```sh
curl --silent --write-out '\n' --header 'Authorization: Bearer act_…' --header 'Content-Type: application/json' \
  --data '{"model": "standard", "system": "Answer in one word.",
           "messages": [{"role": "user", "content": "Name a bike part."}]}' \
  http://localhost:8080/v1/messages/count_tokens
```

The answer is `{"input_tokens": …}`, and nothing else:

- **It is Actio's own guess,** not a count by the model's tokenizer: the same guess by which a request is held to the model's room, its provider's budget and the credits held for it, which can be as much as a third under or a half over what the model's server counts (see "A guess at token counts" in the [model clients reference](reference/llm.md)).
- **It costs nothing:** no model is asked, so it is answered at once, whatever the model's server is doing, and nothing is counted against the account's usage, the key's pace or what the key has under way.
- **What is counted** is what a message reads of the same request (below): `messages`, each `user`, `assistant`, or `system` for instructions among them, its `content` a string or a list of blocks, of type `text`, and an earlier answer's calls of tools and their results, of type `tool_use` and `tool_result`; `system`, a string or a list of blocks of type `text`; and the `tools` the model is shown, none when `tool_choice` is of type `none` ([ADR 0046](adr/0046-a-messages-model-may-call-its-programs-tools.md)). What an earlier answer's model thought, a block of type `thinking` or `redacted_thinking`, is passed over, as are every other member of the request and the headers `anthropic-version` and `anthropic-beta`.
- **Refused, with a 400 whose words say where:** what a message refuses of the tools (below); a block a message doesn't hold, such as an image or a document, or anything but text in a `system` message; a role other than `user`, `assistant` and `system`, such as OpenAI's `developer`; and messages that are blank `system` messages alone, which leave nothing to ask. A body that isn't of the expected form is a 400 that names where the first thing wrong is.
- **Every error on `/v1/messages`, and on every path below it,** is Anthropic's, `{"type": "error", "error": {"type": …, "message": …}}`, where the rest of `/v1/` answers in OpenAI's form: a key that is missing or isn't known is 401 with `"type": "authentication_error"`, a plan that allows no keys 403, `permission_error`, a model nobody offers 404, `not_found_error`, and the proxy's refusal of a body over 2 MB 413, `request_too_large`, its own 502 while the API doesn't answer, `api_error`, and its own 504 to a request that took too long to arrive, `timeout_error`. An SDK raises its own exception for the status, with the `type` and the words. Every answer here names its request by an id in `request-id`, as Anthropic's API does, which Anthropic's SDKs read as an error's `request_id`, `requestID` in JavaScript, and a result's `_request_id`; an error says it in its body too, as `request_id`, where the proxy's own 413, 502 and 504 say none. The API's log names the request by the same id (see "A request's id, on every answer", above).

### A question, as Anthropic's API answers one

With the same key, `POST /v1/messages` answers a conversation's messages with one message, whole or streamed, in the form Anthropic's Messages API has. Claude Code, Anthropic's coding agent, can be run on it: see [Coding agents](guides/coding-agents.md#claude-code). A message is asked exactly as a chat completion is: of the model named, or of one that stands in for it, at the named model's price, out of the usage limits of the key's account, with the same refusals and failures, each in Anthropic's form ([ADR 0044](adr/0044-a-message-is-asked-as-a-chat-completion-is.md)):

```sh
curl --silent --write-out '\n' --header 'Authorization: Bearer act_…' --header 'Content-Type: application/json' \
  --data '{"model": "standard", "max_tokens": 1024, "system": "Answer in one word.",
           "messages": [{"role": "user", "content": "Name a bike part."}]}' \
  http://localhost:8080/v1/messages
```

The answer is `{"id": "msg_…", "type": "message", "role": "assistant", "model": "standard", "content": [{"type": "text", "text": "…"}], "stop_reason": "end_turn", "stop_sequence": null, "usage": {…}}`:

- **`content`** has a block for each part of what the model wrote, in its order: with `"thinking": {"type": "enabled", "budget_tokens": 1024}`, or any type but `disabled`, a model that can reason is asked to, and what it thought is a block `{"type": "thinking", "thinking": "…", "signature": ""}` before the words' `{"type": "text", "text": "…"}`. Its `signature` is always empty, and a thought sent back is passed over. The budget isn't passed on: a model is told whether to reason, and nothing else. An answer of no words and no thought has no block.
- **`model`** names the model that wrote it: the one asked, or one that stood in for it.
- **`stop_reason`** is `end_turn`, `tool_use` for an answer that called the program's tools (below), `max_tokens` for an answer cut at its longest or at its server's time, `model_context_window_exceeded` at the end of the model's window, or `refusal` when its provider's filter cut it. No model's server says which stop sequence ended an answer: one that stopped at a sequence of `stop_sequences` says `end_turn`, and `stop_sequence` is always `null`.
- **`usage`** says the tokens counted for it, which its credits were counted by: `input_tokens` leaves out what was read from the model's cache, which `cache_read_input_tokens` says, and with `cache_creation_input_tokens`, always 0 here, the three are all that was read.
- **Instructions** are `system`, beside `messages`, and messages of the role `system` among them, as Anthropic's SDKs' types allow, each a string or a list of blocks of type `text`: the model is sent all of them as one, before the conversation, `system` first and then the others in their order ([ADR 0047](adr/0047-a-requests-instructions-reach-its-model-as-one-before-the-conversation.md)).
- **`max_tokens`** may be left out, which Anthropic's API doesn't allow: the answer is then as long as the model and the usage limits allow. `stop_sequences`, 4 at the most, `temperature`, from 0 to 1, and `top_p` go to the model, and `tools` and `tool_choice` (below); every other member, such as `top_k` or `metadata`, is passed over, and so are the headers `anthropic-version` and `anthropic-beta`.

With Anthropic's own SDK, given the installation's address as its base, which it adds `/v1/messages` to itself:

```python
from anthropic import Anthropic

client = Anthropic(api_key="act_…", base_url="http://localhost:8080")
message = client.messages.create(
    model="standard",
    max_tokens=1024,
    messages=[{"role": "user", "content": "Name a bike part."}],
)
print(message.content[0].text, message.usage)
```

With `"stream": true` the message comes as it is written, as Anthropic's API streams one: server-sent events, each an `event:` line that names its type and a `data:` line with the same `type` in its JSON ([ADR 0045](adr/0045-a-message-is-streamed-as-anthropics-api-streams-one-by-the-one-stream.md)). `curl -N` shows each as it comes:

```sh
curl -N --silent --header 'Authorization: Bearer act_…' --header 'Content-Type: application/json' \
  --data '{"model": "standard", "max_tokens": 1024, "stream": true,
           "messages": [{"role": "user", "content": "Name three bike parts."}]}' \
  http://localhost:8080/v1/messages
```

- **`message_start`** comes with the model's first piece: the message with nothing in it yet, its `id`, the `model` that writes it, and in its `usage` what that model reads by Actio's guess, the number `POST /v1/messages/count_tokens` says for the same request, with the other three 0. Nothing is counted yet.
- **A block for each part of the answer,** as the whole message has its `content`: `content_block_start`, with the block empty, `{"type": "thinking", "thinking": "", "signature": ""}` or `{"type": "text", "text": ""}`, its `index` counting the blocks from 0; a `content_block_delta` for each piece the model writes, `thinking_delta` for what it thinks and `text_delta` for its words; and `content_block_stop` before the next block begins, or once the answer has ended. A thought's signature stays empty: no `signature_delta` comes.
- **`message_delta`**, once the request is recorded and never before, says why the model stopped, as the whole message's `stop_reason`, and in its `usage` all four numbers of what was counted, which Anthropic's SDKs take over those `message_start` said. Then **`message_stop`**.
- **No `ping`,** and no line that keeps a silent connection open: a stream waits in silence until the model writes, and with a model on Ollama that is as long as a call of a tool takes to write (see "A program's own tools", above).

With the SDK, its `stream()` helper ends with the same message a whole answer is, member for member; `create(stream=True)` hands on each event:

```python
with client.messages.stream(
    model="standard",
    max_tokens=1024,
    messages=[{"role": "user", "content": "Name three bike parts."}],
) as stream:
    for words in stream.text_stream:
        print(words, end="", flush=True)
    print("\n", stream.get_final_message().usage)
```

A stream begins with the model's first piece. Until then, a refusal or a model that can't answer is a status, as for a whole message, and the SDK raises its error for it. After it, what goes wrong is the stream's last event, `event: error`, whose `data` is the error a whole message would have been given, with no `content_block_stop`, `message_delta` or `message_stop` after it: the Python SDK raises it as its `APIStatusError`, with the stream's status, 200, and the error's `type` and words, the JavaScript SDK as its `APIError`, with no status. A stream that ends without `message_stop` or `error`, as when the server's process dies in the middle, is a message whose `stop_reason` is `None` to the Python SDK's helper, and an error to the JavaScript SDK's.

- **Not done, and refused with a 400 whose words say where:** an answer in JSON's form, `output_config.format`; and, as for the count, a block a message doesn't hold, such as an image or a document, or anything but text in a `system` message, and a role other than `user`, `assistant` and `system`. A model that can't reason, asked to, is refused with words that say to leave `thinking` out or send its type as `"disabled"`.
- **A key's messages count with its chat completions,** and its responses (below): one pace, `key_requests_a_minute`, and one number under way, `key_answers_at_once`, for all, whichever form the key speaks, each refused in the words of the form it was asked in, such as `This key asks faster than the plan of its account, "Developer", allows: 60 messages a minute. Try again in 1 second.`, with `Retry-After` and `retry-after-ms`, which Anthropic's SDKs read first. A message's answers say what the request's take left of the pace as a chat completion's do (above), in the headers Anthropic's API says a pace of requests in: `anthropic-ratelimit-requests-limit`, `anthropic-ratelimit-requests-remaining`, and `anthropic-ratelimit-requests-reset`, the moment the key may ask that many again, in RFC 3339 and UTC, at whole seconds rounded up, such as `2026-12-06T15:04:05Z`. A chat completion's then say one fewer in OpenAI's names, and the other way round: one pace for both. The SDK gives them from `client.messages.with_raw_response.create(…)`, whose `headers` have them. The account's usage, and what a message cost, are said beside them by the very names a chat completion's answers say them in, on the same answers (above): `x-usage-session-limit`, `x-usage-session-remaining` and `x-usage-session-reset`, the week's three, and `x-usage-cost`; a stream says the windows at its start, and its cost in `message_delta`'s `usage` alone, as tokens.
- **A refusal for now** is a 429 with a `Retry-After`, which Anthropic's SDKs wait out by themselves however long it is, the program's call not returning until then: past two minutes it carries `x-should-retry: false`, and they don't try it again. A usage limit reached carries `x-should-retry: false` too, and the windows as they stand.
- **A model that failed,** the server, and a program that closes its connection before the answer is whole, are as for a chat completion: a 503, 502 or 504 that costs nothing, but the three 502s a program can bring about with tools (below), which are counted and carry `x-should-retry: false`, and in a stream that has begun the same error is its last event; and a closed connection stops the model, streamed or not, what it was sent to read and what it had written counted.

#### A program's own tools, as Anthropic's API offers them

A message's model may call the program's own tools too, exactly as a chat completion's may (see "A program's own tools", above), in Anthropic's form: the answer holds each call as a block of type `tool_use`, after the words, and says `"stop_reason": "tool_use"`; the program runs each tool itself, and sends the answer back with a block of type `tool_result` for each call, by its id, in a `user` message after it. Actio passes the tools on, and runs none ([ADR 0046](adr/0046-a-messages-model-may-call-its-programs-tools.md)):

```python
weather = {
    "name": "get_weather",
    "description": "The weather in a city, now.",
    "input_schema": {
        "type": "object",
        "properties": {"city": {"type": "string"}},
        "required": ["city"],
    },
}
messages = [{"role": "user", "content": "What is the weather in Izmir?"}]
message = client.messages.create(model="standard", max_tokens=1024, messages=messages, tools=[weather])
calls = [block for block in message.content if block.type == "tool_use"]
messages += [
    {"role": "assistant", "content": message.content},
    {
        "role": "user",
        "content": [
            {"type": "tool_result", "tool_use_id": call.id, "content": "Sunny, 18 degrees."}
            for call in calls
        ],
    },
]
message = client.messages.create(model="standard", max_tokens=1024, messages=messages, tools=[weather])
print(message.content[0].text)
```

- **`tools`:** each a tool the program runs, its `type` left out or `custom`, a `name`, a `description`, and an `input_schema` passed on as it is; Anthropic's own tools, such as web search or bash, which its servers run or define, are refused, and so are two tools of one name.
- **`tool_choice`:** `{"type": "auto"}`, or left out, lets the model decide; `{"type": "none"}` shows it no tools at all; `{"type": "any"}`, or one tool by its name, `{"type": "tool", "name": "get_weather"}`, asks for a call, and with a tool named a call of another is dropped; `"disable_parallel_tool_use": true` keeps the model's first call alone. A call required and not made is the 502 "The model didn't call a tool, as the request's `tool_choice` requires. Try again, or send `tool_choice` as {"type": "auto"}.", as a status, streamed too, counted for what the model wrote, as a chat completion's is.
- **Streamed,** each call is a block of its own, whole: its `content_block_start`, with its `input` empty, one `content_block_delta` of type `input_json_delta` with all of its input as JSON's text, and its `content_block_stop`. The SDK's `stream()` helper gives the final message with the calls.
- **A result** comes before any words in its message, names a call of an earlier answer before it by `tool_use_id`, and holds text, a string or blocks of type `text`; `is_error` is passed over.
- **A call of a Gemini model's** carries the signature of the model's thought beside its input, `"extra_content": {"google": {"thought_signature": "…"}}`, which both of Anthropic's SDKs keep and send back with the block, as above (ADR 0038).
- **The SDKs' own tool runners** keep the conversation on Anthropic's servers by default, and send only the messages since the last answer. No conversation is kept here: a request with a `thread` is refused, at the count too, in words that say so. Create the runner with `thread=False` (`client.beta.messages.tool_runner(…, thread=False)`; in JavaScript, `toolRunner({…, thread: false})`), and it sends every message with each request.
- **Not done:** a call's id is its model's server's own, never one of Anthropic's `toolu_…`; and nothing checks the input against the tool's schema.

### A question, as OpenAI's Responses API answers one

With the same key, `POST /v1/responses` answers a conversation with one response, whole or streamed, in the form OpenAI's Responses API has, which OpenAI's SDKs offer beside chat completions. Codex, OpenAI's coding agent, which speaks this API alone, can be run on it: see [Coding agents](guides/coding-agents.md#codex). A response is asked exactly as a chat completion is: of the model named, or of one that stands in for it, at the named model's price, out of the usage limits of the key's account, with the same refusals and failures, in OpenAI's form, and the same headers of the key's pace and the account's usage ([ADR 0052](adr/0052-a-response-is-asked-and-streamed-as-a-chat-completion-is.md)):

```sh
curl --silent --write-out '\n' --header 'Authorization: Bearer act_…' --header 'Content-Type: application/json' \
  --data '{"model": "standard", "instructions": "Answer in one word.", "input": "Name a bike part."}' \
  http://localhost:8080/v1/responses
```

The answer is `{"id": "resp_…", "object": "response", "created_at": …, "status": "completed", "error": null, "incomplete_details": null, "model": "standard", "output": [{"id": "msg_…_0", "type": "message", "status": "completed", "role": "assistant", "content": [{"type": "output_text", "text": "…", "annotations": []}]}], "parallel_tool_calls": true, "tool_choice": "auto", "tools": [], "usage": {…}}`:

- **`output`** has an item for each part of what the model wrote, in its order: with `"reasoning": {"effort": "low"}`, or any `effort` but `none`, a model that can reason is asked to, and what it thought is an item `{"type": "reasoning", "summary": [], "content": [{"type": "reasoning_text", "text": "…"}]}` before the words' `message`; and after them an item of type `function_call` for each call of the program's functions (below). Each item's `id` is its kind's prefix, the request's id and its place.
- **`status`** is `completed`, or `incomplete` for an answer that was cut, whose `incomplete_details` says `max_output_tokens` for one cut at its longest, at the end of the model's window or at its server's time, or `content_filter`; its last item, when it is a message, says `incomplete` too.
- **`usage`** says the tokens counted for it: `input_tokens`, of which `input_tokens_details.cached_tokens` came from the model's cache, and `output_tokens`, what the model thought among them. `cache_write_tokens` and `reasoning_tokens` are always 0 here: nothing writes to a cache on a request's behalf, and a thought isn't counted apart.
- **`input`** is a string, one question, or a list of items, oldest first: messages, each with a `role`, `user`, `assistant`, `system` or `developer`, and a `content` that is a string or a list of parts of type `input_text` or `output_text`; an earlier answer's items, sent back as they came, its calls of functions among them; each call's result, `{"type": "function_call_output", "call_id": …, "output": "…"}`; and what an earlier answer's model thought, of type `reasoning`, which is passed over. `instructions` go first, and instructions among the messages, `system` and `developer`, are joined with them, as for a chat completion. `max_output_tokens`, `temperature`, `top_p` and `parallel_tool_calls` are taken as a chat completion's are; `store`, `include`, `metadata` and every other member are passed over: nothing is kept, whatever `store` says.

With OpenAI's own SDK, `client` as above:

```python
response = client.responses.create(
    model="standard", instructions="Answer in one word.", input="Name a bike part."
)
print(response.output_text, response.usage)
```

- **Not done, and refused with a 400 that names the member as its `param`:** `previous_response_id`, `conversation` and `prompt`, since nothing is kept here between requests: send the whole conversation in `input` with each request; `background` as `true`; a tool that isn't a function, such as OpenAI's web search or a group of tools, and two tools of one name; an answer in JSON's form, `text.format`, which the SDK's `responses.parse()` sends; and in `input`, an item of another type, a role of another name, a part that isn't text, such as an image, and a result of no call before it, among them one that has no `call_id` and names its tool by `name` and `namespace`, a form OpenAI's own SDK types. A body that isn't of the expected form is a 400 that names where the first thing wrong is, such as `input[0].content`.
- **A key's responses count with its chat completions and its messages:** one pace and one number under way for all three, each refused in its own words, such as `This key asks faster than the plan of its account, "Developer", allows: 60 responses a minute. Try again in 1 second.`, and its answers say the pace in OpenAI's three headers, the account's usage in Actio's own, and the request's id in `x-request-id`, as a chat completion's do (above).

With `"stream": true` the response comes as it is written, as OpenAI's Responses API streams one: server-sent events, each an `event:` line that names its type and a `data:` line with the same `type` in its JSON, and a `sequence_number` that counts the events from 0. `curl -N` shows each as it comes:

```sh
curl -N --silent --header 'Authorization: Bearer act_…' --header 'Content-Type: application/json' \
  --data '{"model": "standard", "stream": true, "input": "Name three bike parts."}' \
  http://localhost:8080/v1/responses
```

- **`response.created`** and **`response.in_progress`** come with the model's first piece, each with the response as it stands: `in_progress`, nothing in its `output`, and `usage` `null`.
- **An item for each part of the answer,** as the whole response has its `output`: `response.output_item.added`, with the item empty, at its `output_index`, from 0; for words or a thought, `response.content_part.added`; a `response.output_text.delta`, or `response.reasoning_text.delta`, for each piece the model writes; and once the item ends, before the next begins, its text whole in `response.output_text.done` or `response.reasoning_text.done`, then `response.content_part.done` and `response.output_item.done`, with the item whole. A call of a function is an item of its own, its arguments whole in one `response.function_call_arguments.delta`, then `response.function_call_arguments.done` and `response.output_item.done`. The items come in the order the model wrote them, so words after a call are an item after it, where a whole answer has its calls last; sent back, such words are taken as their answer's all the same.
- **`response.completed`**, once the request is recorded and never before, has the response whole, with its `usage`; for an answer that was cut it is **`response.incomplete`**, which OpenAI's Python SDK's `stream()` helper raises for, as it does for any stream without `response.completed`, where the JavaScript SDK's gives the response it was told last.
- **What goes wrong after the first piece** is the stream's last event, **`response.failed`**, whose response is `failed`, with the items that had ended, no `usage`, and an `error` whose `code` is `context_length_exceeded` for a conversation too long for the model and `server_error` for anything else, and whose `message` is what a whole answer's error would have said. Nothing follows it, and no event of type `error` is ever sent. Before the first piece, a refusal or a model that can't answer is a status, as for a whole answer.

With the SDK, `create(stream=True)` hands on each event, and its `stream()` helper ends with the response that `response.completed` holds:

```python
with client.responses.stream(model="standard", input="Name three bike parts.") as stream:
    for event in stream:
        if event.type == "response.output_text.delta":
            print(event.delta, end="", flush=True)
    print("\n", stream.get_final_response().usage)
```

A program's own functions are offered as `tools`, each flat, `{"type": "function", "name": …, "description": …, "parameters": {…}}`, and called by a chat completion's rules (see "A program's own tools", above), `tool_choice` being `"auto"`, `"none"`, `"required"` or one function by its name, `{"type": "function", "name": "get_weather"}`. The answer's calls are its items of type `function_call`, each with its `call_id`; the loop's next request sends the answer's items back as they came, and after them each call's result, by its `call_id`:

```python
weather = {
    "type": "function",
    "name": "get_weather",
    "description": "The weather in a city, now.",
    "parameters": {
        "type": "object",
        "properties": {"city": {"type": "string"}},
        "required": ["city"],
    },
}
conversation = [{"role": "user", "content": "What is the weather in Izmir?"}]
response = client.responses.create(model="standard", input=conversation, tools=[weather])
calls = [item for item in response.output if item.type == "function_call"]
conversation += response.output + [
    {"type": "function_call_output", "call_id": call.call_id, "output": "Sunny, 18 degrees."}
    for call in calls
]
response = client.responses.create(model="standard", input=conversation, tools=[weather])
print(response.output_text)
```

A call of a Gemini model's carries the signature of the model's thought beside it, `"extra_content": {"google": {"thought_signature": "…"}}`, which the SDK keeps and sends back with the item, as above. A program that drops a member it doesn't know, as Codex does, sends the call back without it, and the model is sent Google's stand-in in its place (ADR 0038).

## Channels

A channel is another service's chat that this installation answers in: a Telegram bot, or a WhatsApp number. Whoever writes there needs no account of Actio's: each chat is a guest of its own, with a conversation of its own, answered by the default model of `config/models.toml` under the usage limits of a guest of the page ([ADR 0077](adr/0077-a-telegram-chat-is-a-guest-whose-messages-are-fetched-by-the-apis-process.md)).

**A Telegram bot** needs its token, which Telegram's @BotFather gives, in `.env`, and then `make up` or `make dev` again:

```sh
TELEGRAM_BOT_TOKEN=1234567890:AA…
```

It answers the private text messages it is sent, also from a laptop behind a router, since Actio asks Telegram for them. Anyone who finds the bot can write to it. See [A Telegram bot](guides/telegram.md).

**A WhatsApp number** on Meta's WhatsApp Business Platform needs four settings in `.env`, which `.env.example` explains: `WHATSAPP_ACCESS_TOKEN`, `WHATSAPP_PHONE_NUMBER_ID`, `WHATSAPP_APP_SECRET` and `WHATSAPP_VERIFY_TOKEN`. Meta delivers the messages to a webhook of the API's, so it needs a public address with TLS too, and what stands in front of the installation should let that address lead to the webhook alone: otherwise the page, the API and the gateway are reachable from the internet with it.

Without Meta, the channel can be tried on your machine: with the four made up and `WHATSAPP_API_URL` naming its port in `.env`, and the stack started again, `make whatsapp-stand-in`, which needs uv, as `make dev` does, delivers each line you type as a person's text, and prints what the API sends back. That is also the only place where a reply was seen so far: none has reached a phone through Meta. See [A WhatsApp number](guides/whatsapp.md).

**The knowledge base** is what the chats on both are answered from: the PDF, Word and text files of a folder. A load replaces all that it held before:

```sh
make knowledge dir=evals/retrieval/kb/velora   # the help pages of a made-up bike shop
make knowledge                                 # say what it holds
```

It needs the model that embeds, `ollama pull bge-m3` (see [Models](#models)). Whom the channels answer for, as `ACTIO_CHANNELS_ANSWER_FOR="Velora Cycles"`, is a line of `.env`, read when the stack is started again: the model is told that it is their AI assistant. See [The knowledge base](guides/knowledge-base.md).

**The inbox** is where a person takes over a chat that asked for one. An account opens it on a plan with `inbox = true` in `config/plans.toml`, which in the shipped file is `dev` alone:

```sh
make plan email=ada@example.com plan=dev
```

At <http://localhost:8080/inbox> it then reads the chats that asked, takes one over, answers in it and hands it back. As long as an account may, a chat that asks for a person is told that someone may take it over, whether or not anybody looks there; where none may, it is told that nobody can. See [The inbox](guides/telegram.md#the-inbox-the-chats-that-asked-for-a-person).

What a chat there does badly or not at all, and what running one asks of you, is on the page of known limitations: [A chat in Telegram or WhatsApp](known-limitations.md#a-chat-in-telegram-or-whatsapp), and [Running a Telegram bot or a WhatsApp number](known-limitations.md#running-a-telegram-bot-or-a-whatsapp-number). How many new people each channel takes, `ACTIO_LIMIT_GUESTS_PER_CHANNEL`, is under [Configuration](#configuration), below.

## What the API counts

The API counts, in its own process, every request it answers and every request it refuses, and says the counts at `GET /metrics`, in Prometheus's text format ([ADR 0051](adr/0051-the-api-counts-what-it-answers-and-says-it-at-metrics.md)). The proxy doesn't hand them out: at <http://localhost:8080/metrics> the web app answers 404. They are read at the API's own port, with no session and no key:

- under `make up`, from inside the API's container:

    ```sh
    docker compose exec api python -c "import urllib.request; print(urllib.request.urlopen('http://127.0.0.1:8000/metrics').read().decode())"
    ```

- under `make dev`, where the API listens on your machine:

    ```sh
    curl http://127.0.0.1:8000/metrics
    ```

There are two families of counts:

- **`actio_http_requests_total{method, route, status}`:** every request the API answered, once, when its answer began, a stream's at its start. `method` is `GET`, `HEAD`, `POST`, `PUT`, `PATCH`, `DELETE` or `OPTIONS`, and `other` for any other; `route` the route it matched, as the API's description writes its path, such as `/api/conversations/{conversation_id}` or `/v1/models/{model}`, and `none` for a request that matched no route of the API's, such as a path no route has, `/api/docs`, or a request refused because a page on another site sent it; and `status` the status it was answered with.
- **`actio_refusals_total{route, limit}`:** every request refused with a 429, once more, by its route and by the limit that refused it.

The limits a refusal is counted by:

| `limit` | What refused the request |
|---|---|
| `key_pace` | An API key asked faster than the plan of its account allows, `key_requests_a_minute` |
| `key_at_once` | An API key had as many chat completions, messages and responses under way as its plan allows, `key_answers_at_once` |
| `usage` | The account's usage limit, of the session or of the week, or a request that alone needs more than one of them allows |
| `providers_budget` | No model that could answer had anything left of its provider's limits: refused for now |
| `turn_pace` | Too many messages from one account in a short time, `ACTIO_LIMIT_TURNS_PER_USER` |
| `answers_at_once` | As many answers being written for the account as its plan allows at once, `answers_at_once` |
| `readers` | As many windows or tabs reading answers along as an account may have, six |
| `warm_ups` | Too many requests of one account to load a model, `ACTIO_LIMIT_WARM_UPS_PER_USER` |
| `uploads` | Too many documents uploaded by one account in a short time, `ACTIO_LIMIT_UPLOADS_PER_USER` |
| `guests` | Too many new guests from one network, `ACTIO_LIMIT_GUESTS_PER_ADDRESS` |
| `sign_ups` | Too many sign-up attempts from one network, `ACTIO_LIMIT_SIGNUPS_PER_ADDRESS` |
| `logins` | Too many login attempts, from one network or for one email address, `ACTIO_LIMIT_LOGINS_PER_ADDRESS` and `ACTIO_LIMIT_LOGINS_PER_EMAIL` |
| `password_attempts` | Too many attempts at an account's password, at a change of it or the making of an API key, which take from its logins' attempts, `ACTIO_LIMIT_LOGINS_PER_EMAIL` |

The counts hold nothing of who asked: no address, account, key, model, path a request was sent to, or anything a person wrote. Which key or account was refused is said nowhere, and a refusal writes no line in the log. The counts are the process's own, from its start: a restart, or under `make dev` a reload, starts them again at zero. Each read of them is counted too, as `GET /metrics`.

To keep them over time, run a Prometheus of your own beside `make up`, on the stack's network `edge`, which holds the proxy, the web app and the API, and none of the data. A `prometheus.yml` that reads the API:

```yaml
scrape_configs:
  - job_name: actio
    static_configs:
      - targets: ["api:8000"]
```

And Prometheus, with it, at <http://localhost:9090>:

```sh
docker run --rm --network actio_edge -p 127.0.0.1:9090:9090 -v "$PWD/prometheus.yml:/etc/prometheus/prometheus.yml:ro" prom/prometheus:v3.16.0
```

Actio ships no Prometheus and no dashboard.

## Develop it

```sh
make bootstrap   # checks your tools, installs everything, creates .env
make dev         # starts the stack; Ctrl-C stops the API, with its worker, and the web app
```

`make doctor` lists any missing tools, with install hints. You don't need Node.js itself: pnpm installs the version the project pins.

In this mode, saving a Python file restarts the API, and the worker that runs inside its process, the part behind the background jobs, such as the sweep of expired guests every ten minutes. The browser picks up changes to the web app by itself. Ctrl-C stops them as Docker stops the containers: an answer that is being written gets up to 15 seconds to finish, and is recorded as interrupted after that. Ctrl-\ ends them at once. The proxy's configuration, `deploy/caddy/Caddyfile`, is built into its image: after a change to it, run `make dev` (or `make up`) again to apply it. A mistake in it stops the build, with Caddy's own words, and the proxy that runs goes on as it was. `make dev` first stops any containers that `make up` started, so you can switch between the two modes freely. Postgres keeps its data in a Docker volume in both modes, so it survives restarts. Valkey keeps nothing on disk: after a restart the rate limits start full, and the usage limits are counted up again from the database.

## Talk to a local model from the terminal

The client the chat reaches models with also works on its own. With the development setup above and [Ollama](https://ollama.com/download) 0.40 or newer running:

```sh
ollama pull granite4:micro     # 2.1 GB
uv run actio-llm chat granite4:micro "Say hello in five words." --context 4096
```

The answer streams to your terminal, followed by its token counts and speed. `uv run actio-llm models` lists the models on your machine and what each can do. See the [model clients reference](reference/llm.md).

## Commands

| Command | What it does |
|---|---|
| `make up` | Build and run the whole stack in containers |
| `make dev` | Run the stack with the API and the web app native |
| `make smoke` | Check a running stack: the web page, the API's health and its docs, a guest session, the models and the usage limits, and that the gateway refuses a request without an API key |
| `make down` | Stop all containers; their data is kept |
| `make plan` | Say which plan an account is on, or put it on another: see [Usage limits](#usage-limits) |
| `make knowledge` | Say what the knowledge base holds, which the channels answer from, or load a folder's files into it: see [Channels](#channels) |
| `make whatsapp-stand-in` | Try the WhatsApp channel without Meta: type a person's texts, and read what the stack sends back: see [Channels](#channels) |
| `make check` | Run in one go what CI shares out among several jobs: static checks, tests and builds |
| `make e2e` | Run the end-to-end tests: a stack of its own with a fake model and a web search cut off from the web, driven in a real browser |
| `make docs` | Preview this documentation site at <http://localhost:8001> |

`make help` lists every command.

## Configuration

`make` creates a `.env` file with random passwords the first time it needs one. The file is git-ignored and readable only by you. To change a host port, uncomment it in `.env`:

```sh
ACTIO_HTTP_PORT=8080      # the web app and the API, through Caddy
ACTIO_POSTGRES_PORT=5432  # make dev only
ACTIO_VALKEY_PORT=6379    # make dev only
ACTIO_SEARXNG_PORT=8088   # make dev only: the web search
```

If people reach Actio under another address than `http://localhost:8080`, say so in `.env` too:

```sh
ACTIO_PUBLIC_URL=https://chat.example.com
```

The API accepts changes only from pages at that address, and over HTTPS it marks the session cookie `Secure`. See [ADR 0009](adr/0009-sessions-in-the-database.md).

Actio listens on this machine alone, without TLS, so a public address has a tunnel or another proxy in front of it. Then set this beside it:

```sh
ACTIO_TRUSTED_PROXIES=private_ranges
```

Without it every visitor comes from that proxy's one address, and the limits per address, below, count all of them together. `private_ranges` stands for a proxy on this machine.

The proxy must itself write the visitor's address into the header `X-Forwarded-For`, in the place of whatever the visitor sent there. nginx does when it is told `proxy_set_header X-Forwarded-For $remote_addr;`. Behind one that only passes the header on, visitors choose the address they are counted under.

A quick tunnel of Cloudflare's appends the address it saw the visitor at, and Actio's proxy takes the last one, so behind it `private_ranges` is all that this setting needs: tried on 2026-12-26 with `cloudflared` 2026.11.2, the API was told the visitor's own public address, also for requests that claimed another. The name of a new quick tunnel took about half a minute to exist, and a resolver that is asked for it sooner remembers it as missing: wait a minute before you open the address anywhere.

With a CDN in front of that proxy, name the CDN's addresses too, `"private_ranges 198.51.100.0/24"`, and have the proxy append to the header the CDN wrote: in nginx, `$proxy_add_x_forwarded_for` in the place of `$remote_addr`. Several ranges are one value, with spaces between them and quotes around it. Without the quotes `make up` reads the line all the same, but `make dev` reads `.env` through the shell, which takes the second range for a command, and stops. With a comma between two ranges, or a word that is no address, the proxy doesn't start, and the whole site is away: `docker compose logs caddy` names what it couldn't read.

Check it after `make up`, by claiming a false address from another network than the server's:

```sh
curl -H 'X-Forwarded-For: 6.6.6.6' 'https://chat.example.com/api/healthz?whose'
docker compose logs api | grep whose   # on the server
```

The line names the address you asked from, the public one of your network. If it names something else:

- `6.6.6.6`: the proxy passes the header on as it came, or appends to it and saw you at a private address;
- a private address, such as `172.18.0.1`: the setting is missing, or the proxy sends no address;
- another public address: a CDN's, which isn't named.

See [ADR 0011](adr/0011-rate-limits-as-token-buckets-in-valkey.md), revisions of 2026-12-24 and 2026-12-27.

A public installation should also come back by itself, which a stack on your own machine doesn't. Add this line to `.env`, and run `make up` again:

```sh
COMPOSE_FILE=compose.yaml:compose.demo.yaml
```

Docker then starts every service again when it ends, killed for memory say, and after a reboot, if Docker itself starts with the machine. What you stop yourself stays stopped. After a mistake in a file of `config/`, `make up` fails, and Docker goes on starting the API until the file is right: `docker compose logs api` names the mistake. See [ADR 0024](adr/0024-background-jobs-in-a-queue-in-postgres.md), revision of 2026-12-24.

The same line lets one address start 3 new guests a day, in the place of 30 an hour, and try 3 sign-ups a day, in the place of 10 an hour: each guest and each account has an allowance of their own. That is 3 for each visitor only with `ACTIO_TRUSTED_PROXIES` set, above, and 3 for all of them together without it. `ACTIO_LIMIT_GUESTS_PER_ADDRESS` and `ACTIO_LIMIT_SIGNUPS_PER_ADDRESS` in `.env` say other numbers. See [ADR 0020](adr/0020-usage-limits-on-turns.md), revisions of 2026-12-24 and 2026-12-25.

A Telegram bot takes 30 new people a day with that line, in the place of 30 an hour, and a WhatsApp number 30 of its own, whatever an address may start. `ACTIO_LIMIT_GUESTS_PER_CHANNEL` in `.env` says another number. See [ADR 0077](adr/0077-a-telegram-chat-is-a-guest-whose-messages-are-fetched-by-the-apis-process.md), revision of 2026-12-25.

On a provider's key that is paid for, state in the models file, for each model on it, `requests_a_day` and `tokens_a_day` as what you are willing to spend a day, not as what the provider would take (see [Models](#models)). Actio keeps to nine tenths of each, for all visitors together. What was used comes back steadily, so the first day, or one after a quiet day, can take up to twice that, and a restart of Valkey starts the count over: set a limit at the provider too, where it has one.

New guests, sign-ups and password attempts are rate-limited, and so is what one account asks of the models, and the documents it uploads. A limit is written as a count per `second`, `minute`, `hour` or `day`: `30/hour` allows 30 at once, then one more every two minutes. These are the defaults:

```sh
ACTIO_LIMIT_GUESTS_PER_ADDRESS=30/hour   # new guests from one address
ACTIO_LIMIT_SIGNUPS_PER_ADDRESS=10/hour  # sign-up attempts from one address
ACTIO_LIMIT_LOGINS_PER_ADDRESS=30/hour   # login attempts from one address
ACTIO_LIMIT_GUESTS_PER_CHANNEL=30/hour   # new people who write to the Telegram bot, and as many to the WhatsApp number
ACTIO_LIMIT_LOGINS_PER_EMAIL=10/hour     # password attempts for one account, from anywhere, API keys made among them
ACTIO_LIMIT_TURNS_PER_USER=120/hour      # messages one account, a guest included, sends to a model
ACTIO_LIMIT_WARM_UPS_PER_USER=120/hour   # requests of one account to have a model loaded ahead
ACTIO_LIMIT_UPLOADS_PER_USER=60/hour     # documents one account, a guest included, uploads
```

Everyone behind one router shares an address. With Docker Desktop, every browser on your machine does. Raise the first limit for a classroom; for a public demo, `compose.demo.yaml` lowers it, the second and a channel's, above. See [ADR 0011](adr/0011-rate-limits-as-token-buckets-in-valkey.md).

## Troubleshooting

**"Address already in use"**
:   Another program holds a port Actio needs. That's 8080 for both modes, or `ACTIO_HTTP_PORT` if you changed it. `make dev` also needs 3000 (the web app) and 8000 (the API). Stop the other program, or change `ACTIO_HTTP_PORT`.

**`/api/readyz` says `migrations pending`, `unreachable` or `not working`**
:   The API is running but can't do its work yet. `migrations pending`: the database is older than the code; `make up` and `make dev` both apply the missing migrations when you run them again. `unreachable`: Postgres or Valkey isn't running or refuses the password; `docker compose ps` shows their state, and the API's log says more. Under `make dev`, `"worker": "not working"`: the worker inside the API's process, which runs the background jobs, hasn't started yet, or can't work. It says why in the API's log, in lines that say `The worker can't work` or `The worker ended with an error`, and tries again every ten seconds.

**"Too many new guests from your network", or another 429**
:   A rate limit was reached. The page shows the answer, which says how long to wait; its `Retry-After` header says it in seconds. On your own machine, raise the limit in `.env` (see [Configuration](#configuration)) and run `make up` or `make dev` again.

**"This key asks faster than the plan of its account … allows"**
:   A program asked the developer gateway for more chat completions with one API key than the plan of its account allows in a minute, `key_requests_a_minute` in `config/plans.toml`: see [A question, as OpenAI's API answers one](#a-question-as-openais-api-answers-one). Nothing in `.env` changes it. OpenAI's SDKs wait the `Retry-After` out by themselves, a minute at most, by `retry-after-ms` first, and try again, twice more at most as they ship, and so do Anthropic's for a message. A program that asks in a loop is better slowed down: each answer says how many more it may ask right away, `x-ratelimit-remaining-requests`, or on a message `anthropic-ratelimit-requests-remaining`, and when the key may ask its whole pace again, and `GET /api/key` says the plan's number. To allow more, raise the plan's number, up to 600, or leave it out, and run `make up` or `make dev` again.

**"This key asks for more chat completions at once than the plan of its account … allows"**
:   A program has as many chat completions under way with one API key as the plan of its account allows at once, `key_answers_at_once` in `config/plans.toml`: see [A question, as OpenAI's API answers one](#a-question-as-openais-api-answers-one). Nothing in `.env` changes it. The refusal says no wait: one more is let in as soon as one of those under way is answered. A program that sends many at once is better made to wait for its answers. To allow more, raise the plan's number, or leave it out, and run `make up` or `make dev` again. Should Valkey have been unreachable while a request ended, its place comes back by itself within a minute.

**"… can't take this message right now", "This model can't take this request right now"**
:   Not a rate limit of Actio's own, and nothing in `.env` changes it. The models file states what a model's provider takes in a minute and a day (`requests_a_minute`, `requests_a_day`, `tokens_a_minute`, `tokens_a_day`), and by Actio's count of what it sent, or by what the provider itself said when it last refused a request, no model that could answer, the model asked, which the words name by its title, or one that stands in for it, has anything left for this question right now. Another model on offer may answer it at once: where the page offers a choice of models it says so, "or choose another model", and the picker's menu says of each model whether it is at its provider's limit. The chat counts down how long to wait, as the API's answer says it, and the API's log names each model, its wait and the limit in the way, "its provider's own wait" for the second. Restarting the API forgets a provider's wait. If it comes often, check the file's figures against the provider's plan, or give the model one that stands in for it (`then`): a model that states no limit is without budget only while a wait its provider named runs, and a local one, whose server names none, never. So with a local model in the chain, the question is refused only when it doesn't fit that model.

**The chat says a conversation "doesn't exist, or belongs to another session"**
:   A guest's conversations go with the guest's session, which lasts a day and lives in one browser. The address of a guest's conversation opens nowhere else, and not after that day.

**A model is `missing` or `unreachable`**
:   The chat says so above the message box, `GET /api/models` says so, and `make smoke` notes it. `missing`: Ollama runs but hasn't got the model; `ollama pull` it, by the name in `config/models.toml`. `unreachable`: Ollama isn't running, or isn't where the API looks. If it runs on another machine, set `ACTIO_OLLAMA_URL` in `.env`. It takes up to 15 seconds for a change to show. A question asked within five minutes of the last time Actio asked the server about its model, for a question or for the page, may still be sent to a model whose server has stopped since, once: a model that stands in for it answers, or the answer fails, and the question after that is told.

**The API doesn't start, and says `actio: … models.toml: …` or `actio: … plans.toml: …`**
:   One of the two files in `config/` has a mistake, and the line says which. Fix it and start again. A model that is offered in `models.toml` and has no price in `plans.toml` is such a mistake. So is a number written in quotes, `"8192"`, or a whole number written with a fraction, `8192.0`, and `"true"` in quotes: each is written as TOML writes it, `8192` and `true`.

**"You've reached your usage limit"**
:   The session's allowance, or the week's, is used up: see [Usage limits](#usage-limits). The page says when it starts over, and counts down to it. On your own machine, raise the limits in `config/plans.toml`, or leave them out, and run `make up` or `make dev` again.

**"2 answers are already being written for you"**
:   As many answers are on their way, in your other conversations, as your plan allows at once: see [Usage limits](#usage-limits). Wait for one to finish, or open its conversation and stop it, then send the question again: it is still in the box. To allow more, raise `answers_at_once` in `config/plans.toml`, or leave it out, and run `make up` or `make dev` again.

**An answer takes long to begin while another is being written**
:   The model's server writes one answer at a time, so this one waits its turn inside Actio, says behind how many other answers, and begins when they are done. The API's log says how long it waited: `turn …: waited 12.3 s for the model's server`. If the server can write several at once, say how many in `config/models.toml`: see [Models](#models).

**"This is too much to send at once"**
:   A request to the API was larger than the proxy in front of it lets through: 2 MB for a question, or for a program's request under `/v1/`, and 32 KB for nearly every other. A question has room for 100,000 characters, which is far less than its 2 MB. A document's upload has room for 10 MB, and a larger file is refused with "This file is too large: Actio takes a document of at most 10 MB." ([ADR 0055](adr/0055-a-document-is-uploaded-and-kept-in-postgres.md)).

**"The server is taking in too much at once"**
:   The API holds 24 MB of large requests at once, those over 32 KB, so that they can't take all its memory, and refused this one for now, with a 503. Send it again in a moment ([ADR 0023](adr/0023-answers-that-wait-their-turn.md), revision of 2026-12-24).

**"Input holds too many values"**
:   A request's body held more values than the API looks through: 1,000 on the chat's own routes, and 50,000 in a program's request under `/v1/`, where every object, list, string, number, boolean and `null` is one, at whatever level. It is refused for that alone, a 422, or a 400 under `/v1/`, whatever else it holds. Send less in one request ([ADR 0023](adr/0023-answers-that-wait-their-turn.md), revision of 2026-12-24).

**"The server isn't answering right now"**
:   The proxy is running, and the API behind it doesn't answer: it is starting, starting again or stopped. The page and a program get this as a 502, from the proxy. `docker compose ps` shows the API's state, and its log says more. Under `make dev` the API starts again after a change to its code, and answers a moment later.

**"This request took too long to arrive"**
:   A request has two minutes to arrive whole. The proxy cuts it off after that, or once nothing more of it came for a minute, with a 504, or now and then a 499 without a word. A document of 10 MB needs a line that sends 0.7 Mbit/s: on a slower one, choose a smaller file ([ADR 0005](adr/0005-container-images.md), revision of 2026-12-24).

**"Something went wrong on the server"**
:   A mistake of Actio's own, answered 500. The API's log has it, with its trace.

**"This answer broke off: the server that was writing it was restarted, or stopped answering"**
:   The API was stopped in the middle of an answer: by `make down`, by `make up` after a change, or by a saved file under `make dev`. It gives the answers being written 15 seconds to finish, then keeps what each had written and marks it interrupted. If the API was killed instead, or fell silent for a minute while it wrote, the answer is marked so once it has been silent that long, with what it had written when it last saved it: an answer that is being written is saved every 15 seconds. Such an answer costs nothing. **Try again** asks for it once more.

**`make down` takes a quarter of a minute**
:   An answer was being written: see the entry above. With none under way it takes a second or two.

**"An answer to this is still being written", and it stays**
:   The answer is being written at the server, and the page can't read along with it: the stream of its words was lost, as after a restart of Valkey, or couldn't be asked for. It can't be asked for when six of your windows or tabs already read along with answers, the most one account may. Otherwise the page shows the words as they arrive. It looks again every second and a half, and shows the answer when it is done. **Stop** is in the box meanwhile, and ends the answer there, with what it had written kept. If the API was killed while writing it, nothing ever finishes it: the page notices a minute after the answer was last heard from, shows what had been written when it was, and offers to try again.

**A question answers 503, "Usage can't be counted right now"**
:   The API can't reach Valkey, where usage is counted, and refuses instead of answering uncounted. `/api/readyz` and `docker compose ps` show what is down.

**Logging in answers 503, "This can't be done right now"**
:   The API can't reach Valkey, so it can't count attempts, and refuses them instead of letting them through uncounted. `/api/readyz` and `docker compose ps` show what is down. People who are already logged in are not affected.

**"Too many people are logging in right now"**
:   The API checks two passwords at once, each of which takes 64 MB, and lets 32 more wait their turn. One more, at a login, a sign-up, a change of the password or the making of an API key, is refused for now, with a 503. Try again in a moment. The attempt was counted, as any other ([ADR 0010](adr/0010-accounts-with-a-password.md), revision of 2026-12-24).

**Postgres rejects its password after you recreated `.env`**
:   Postgres keeps the password it was first started with. Delete the local data with `docker compose down --volumes`, then start again.

**`make dev` on Linux**
:   `make dev` relies on Docker Desktop to route containers to services on your machine's 127.0.0.1, which plain Docker Engine doesn't do. Use `make up` instead.
