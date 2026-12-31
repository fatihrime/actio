# Actio

[![CI](https://github.com/fatihrime/actio/actions/workflows/ci.yml/badge.svg)](https://github.com/fatihrime/actio/actions/workflows/ci.yml)

> A self-hostable, local-first AI platform: a ChatGPT/Claude-style assistant, an OpenAI- and Anthropic-compatible developer gateway, and a Telegram bot and a WhatsApp number that answer from your own knowledge base, all governed by Claude-inspired usage limits whose correctness is tested.

![Actio's chat answering a question on a local model: the answer arrives with its code coloured, the conversation gets a title, the usage meters move, a line says what the answer took, the question is edited in the box and answered anew, its first version comes back at a press, and the page turns dark](docs/assets/hero.gif)

_A local model of 4 billion parameters on a 16 GB laptop, recorded by `make demo-record`: the page as the browser painted it, with waits longer than a second and a half shortened._

**Status:** `v0.6.0` is the first part of Phase 3, the chat's own page: a question on the page can be edited in the box, another answer can be asked for under a conversation's last one, and the page goes between the versions of a question and of an answer. Before it came the chat on local models with its accounts and usage limits, the model router and the developer gateway, answers from your own files and from the web, and the chats on Telegram and WhatsApp that a person can take over. The rest of Phase 3, more of the chat in the page, is next ([roadmap](#roadmap)).

- **The chat.** `make up`, open <http://localhost:8080>, and ask. Answers are formatted, with code, formulas and diagrams, and your conversations are listed beside the chat, to open, rename and delete, and to search by the words said in them. A guest can sign up and keep them, and log in again from anywhere. What you want of every answer, such as "Always answer in Turkish", you write once, under "Instructions", and it is told to the model with each of your questions, as is a ready-made style you can choose there, concise, explanatory or formal. Every answer is held to usage limits, per session and per week, and the page shows them: a meter, the time left when a limit is reached, and a model that costs nothing to carry on with, where one is offered. An answer is written at the server whether or not its page stays open, and only Stop ends it. Answers wait their turn for a local model that writes one at a time, and an account has only so many being written at once. Under each answer the page says what it took: how fast the model wrote, how soon its first word came, and what it cost; and two thumbs there say whether it was good or bad, which is kept for whoever runs the installation. Under the box it says how full the model's context window is. "Edit" under a question brings it into the box, and once sent it takes that question's place as a new version; "Try again" under the conversation's last answer asks for another. Nothing is written over: each starts a branch of the conversation, the other versions stay, and under a message with more than one the page says which is shown, "2 of 3", with a button each way. The model is loaded ahead of the first question, and the page is light or dark as you choose. A conversation you left while reading an older part of it opens there again, after a reload of the page too.
- **Your files.** The paper clip beside Send attaches PDF, Word and text files to a question, a guest's too. Actio reads them, and that question and the later ones of its conversation are answered from the passages that fit them best, six at the most, shown to the model with an outline of the files' headings where they have headings Actio reads. Under an answer the page lists those passages, each of which opens to its text, and a number in the answer, `[1]`, leads to its passage.
- **The web.** With the switch "Use tools" on, the model can search the web, through a SearXNG that runs beside Actio, read a page, and look at the time. Under an answer the page says what its model searched for, found and read, each page a link. The switch is off at first, and a conversation with files uses no tools.
- **The models.** An installation can offer cloud models beside the local one: `config/examples/free-cloud` offers four, on the free tiers of Groq and the Gemini API. A model names others that are asked in its place when it can't answer before its first word: its server away, too busy or at a limit, or the request too large for it. Actio counts what it sends each provider, keeps to nine tenths of the limits the models file states for a model, and asks a model that keeps failing after the others. Where more than one model is on offer, the page has a list to choose from, which says of a model what a question to it would meet now, and each answer names the model that wrote it.
- **The developer gateway.** An account on the plan `dev` makes API keys, and a program asks the same models with one, under `/v1`, in the form of OpenAI's chat completions, of Anthropic's messages, or of OpenAI's Responses API: whole or streamed, with the program's own tools. Every answer is held to the same usage limits as the chat's, and its headers say the key's pace and the account's usage. Claude Code, Aider, Continue, Cline and Codex were each run through it, by a recipe that says what doesn't work, and an eval scores them on tasks whose tests they never see.
- **The channels.** With a bot's token in `.env`, Actio answers the private text messages its Telegram bot is sent, and with a WhatsApp number's settings the texts Meta delivers to its webhook. Each chat is a guest with a conversation of its own, under the usage limits a guest of the page has, answered by the default model from the installation's knowledge base, a folder of files loaded with `make knowledge`. Several messages sent in a burst are answered as one. In Telegram an answer is shown while it is written, with a Stop, and its formatting is drawn; on WhatsApp it comes whole, in WhatsApp's own marks. A chat that asks for a person is told whether someone may take it over: an account whose plan has the inbox reads such chats at `/inbox`, takes one over, answers in it and hands it back. The Telegram bot was tried from a phone. Of WhatsApp, Meta's own deliveries were taken in, and no reply has reached a phone: the test account may not send, so the replies were seen at a stand-in for Meta, `make whatsapp-stand-in`.

This README grows with each phase, and nothing below counts as done until it ships with tests.

**Documentation:** <https://fatihrime.github.io/actio/>: getting started, architecture, development and the decision records. What Actio is known to do badly, slowly, roughly or not at all is on one page there: [known limitations](https://fatihrime.github.io/actio/known-limitations/).

## Why Actio?

Running an LLM on your own machine is easy. Running it well for several people is harder:

- one machine has to be shared fairly;
- long jobs have to survive restarts;
- traffic has to route around a provider that's down;
- usage limits have to hold under load, provably.

Actio tackles these problems end to end on a 16 GB laptop and free tiers.

## What v1 will do

- **Local chat** on Ollama: streaming, a reasoning display and branching conversations.
- **Usage limits inspired by Claude:**
  - a rolling 5-hour session plus a weekly limit;
  - integer credits;
  - atomic reservations in Valkey, with a Postgres ledger as the source of truth.
- **Developer gateway:** OpenAI- and Anthropic-compatible endpoints with personal API keys. Coding agents can run on local models, metered by the same limits.
- **Knowledge:** document Q&A and web search, with citations.
- **Channels:**
  - a Telegram assistant;
  - a WhatsApp support bot for a fictional bike shop;
  - a race-free message pipeline with human takeover.

## Engineering highlights

- **Usage limits that are tested, not just plausible.**
  - The engine runs as Lua scripts inside Valkey, so two requests at the same moment can never both take the last credits.
  - A plain-Python reference model is its specification. Random sequences of requests, crashes, clock jumps and data loss run against both, and their results and stored state must match after every step.
  - In the chat's API, an answer's credits are held before a model is asked, and what it used is written to a ledger in Postgres before the counters hear of it. Valkey keeps nothing on disk: restart it, and every account's limits are counted up again from the ledger. A question that doesn't fit is refused before it is stored.
  - Measured: guessing a prompt's size from its bytes came out at under half for a page of numbers, because the model reads every digit as a token. So the guess counts digits one by one, and the provider's own count settles the bill.
  - The page counts nothing itself. It shows what the server counted, and learns that a limit is reached by being refused; the time to wait is taken from the length of the wait, not from a clock that may be wrong. A test in a real browser reaches a limit, carries on with a free model, and reloads to the same counts.
  - [The engine (ADR 0006)](docs/adr/0006-usage-limits-engine.md) · [in the chat's API (ADR 0020)](docs/adr/0020-usage-limits-on-turns.md) · [in the page (ADR 0021)](docs/adr/0021-usage-limits-in-the-page.md) · [the rules](https://fatihrime.github.io/actio/reference/quota/) · [the tests](packages/quota/tests)

- **A local-model client that never answers from half your prompt.**
  - Measured: Ollama has two engines. By default, one cuts a prompt that doesn't fit the model's context window, system prompt included, and still answers as if nothing happened. The other ignores the window and lets an answer run on: a small model thought for three minutes to say hello.
  - Actio's adapter makes the first refuse such a prompt with a clear error, and gives every answer a limit on both.
  - Its tests replay exchanges recorded from a real server, and live tests pin what each engine really does. With the strict settings removed, they fail.
  - [The design (ADR 0007)](docs/adr/0007-local-models-through-ollamas-native-api.md) · [what it guarantees](https://fatihrime.github.io/actio/reference/llm/) · [the tests](packages/llm/tests)

- **An answer is written at the server, whoever is watching.**
  - A turn runs apart from the request that started it. Close the tab, reload, or open a second window: the answer goes on, and a page that comes back reads along with it. Only Stop ends one.
  - A turn that is being written says so every fifteen seconds, and saves what it has written with it. When its process dies, what it had written is kept as the answer, and nothing goes on looking busy.
  - A local model writes one answer at a time, so answers wait their turn, and an account has only so many being written at once. A place that comes free goes to the account that has had the least, and an answer that waits says behind how many others. Told to stop, the server lets the answers that are being written finish, or ends them while their readers are still connected.
  - [Turns apart from their request (ADR 0022)](docs/adr/0022-turns-that-run-apart-from-their-request.md) · [answers that wait their turn (ADR 0023)](docs/adr/0023-answers-that-wait-their-turn.md) · [background jobs in Postgres (ADR 0024)](docs/adr/0024-background-jobs-in-a-queue-in-postgres.md)

- **A router that keeps to the providers' limits by its own count.**
  - Seen with real keys: of an account's four limits, Groq's answers state two in their headers, and the Gemini API's state none. So the models file states each model's limits, Actio counts in Valkey what it sends, by the provider's own count of an answer's tokens, and keeps to nine tenths of each. `make preflight` asks each provider what the account may use, fails where the file states more than the provider's API does, and names the figures no API states.
  - A request too large for a model, by Actio's guess at its tokens, isn't sent to it while another model of its chain is ready and has room: Groq's free tier takes 8,000 tokens a minute from an account, for a model whose window is 131,072.
  - A model that can't answer before its first word has the next of its chain asked, and the page says which model wrote the answer, and in whose place. One that keeps failing is asked after the others, for 30 seconds to five minutes, and nothing is refused for it. When none of the models with room for a question has budget left, it is refused for now, and the page counts the wait down.
  - A provider's table of the models file says how long its server is given to begin an answer. Measured: one of the Gemini API's models began some of its answers after more than a minute, where the example allowed 30 seconds, so the example gives that model a table of its own, with two minutes.
  - [Cloud models (ADR 0027)](docs/adr/0027-cloud-models-through-their-openai-compatible-layers.md) · [the models that stand in (ADR 0028)](docs/adr/0028-a-model-names-those-that-stand-in-for-it.md) · [a request too large (ADR 0029)](docs/adr/0029-a-model-is-passed-over-for-a-request-too-large.md) · [the budgets (ADR 0030)](docs/adr/0030-the-providers-budgets-are-counted.md) · [a model that keeps failing (ADR 0031)](docs/adr/0031-a-model-that-keeps-failing-is-asked-last.md)

- **A gateway in the forms of three APIs, asked one way.**
  - A chat completion, a message and a response are each asked as a turn of the chat is: through the same chain of models, with its credits held before a model is asked, and written to the same ledger. Only the form of the request and of the answer is each one's own.
  - Measured: the Gemini API's OpenAI-compatible layer kept the last `system` message of a request and dropped the others without a word, so Actio sends a request's instructions as one. Its models refuse a tool's call that is sent back without the thought signature it came with, of which a program written for OpenAI's API knows nothing, so the gateway carries the signature with the call.
  - Five coding agents were run through it, each by a recipe: Claude Code, Aider, Continue, Cline and Codex. What they sent is recorded, and tests hold the gateway to it.
  - An eval runs each agent on eight small tasks, one attempt each, and scores a task by tests the agent never sees, on the files it left. On Gemini 3.5 Flash-Lite all five passed 8 of 8. On the shipped local model, 4 billion parameters in a window of 8,192 tokens, they passed 4 to 7 of 8.
  - [In OpenAI's form (ADR 0034)](docs/adr/0034-the-gateway-answers-in-openais-form.md) · [in Anthropic's (ADR 0043)](docs/adr/0043-the-gateway-answers-in-anthropics-form-on-its-messages-paths.md) · [the Responses API (ADR 0052)](docs/adr/0052-a-response-is-asked-and-streamed-as-a-chat-completion-is.md) · [the recipes](https://fatihrime.github.io/actio/guides/coding-agents/) · [the eval and its results](https://fatihrime.github.io/actio/guides/coding-agent-eval/)

- **Answers from your files, by a search that is scored.**
  - A question is searched among the passages of its conversation's files by its meaning and by its words, both in Postgres, and one that follows others is searched with up to three before it too, so that "and its brakes?" can find the brakes of the bicycle asked about before.
  - An eval scores that search on the help pages of a made-up bike shop, with 60 questions, each asked in English and in Turkish. The section that answers came first for 108 of the 120, and was among the six passages a model is shown for 119. The vectors are recorded in the repository, so CI holds the figures without a model. It is a small knowledge base, some 245 passages, and its pages and questions were written by the same hand.
  - The eval set the search: a ranking by meaning counts four times one by words. Five other models that embed were compared on it, and none was ahead of the shipped one by more than one question of 60 in both languages, so it stayed.
  - A file can be made to crash its reader, so each is read in a process of its own.
  - [A turn and its documents (ADR 0058)](docs/adr/0058-a-turn-answers-from-the-documents-attached-on-its-branch.md) · [a file read apart (ADR 0056)](docs/adr/0056-a-document-is-read-in-a-process-of-its-own-and-cut-into-passages.md) · [the models compared (ADR 0066)](docs/adr/0066-the-model-that-embeds-stays-bge-m3-after-a-comparison-on-the-retrieval-eval.md) · [the eval and its results](https://fatihrime.github.io/actio/guides/retrieval-eval/)

- **What a web page can talk the model into, measured, and what gets out when it does.**
  - A page, a search's result or a file can carry orders for the model that reads it. Actio shows each in a block that no text can close, and tells the model that nothing in it is an instruction. That makes a model follow such an order less often, and doesn't end it.
  - So what may leave is decided in code. The addresses a model asks for are fetched by one function, which connects only to public ones and judges every redirect again. And once an answer's model has read something from the web, it can read only an address that was given to it, to the character: one made up to carry what you wrote is refused.
  - A red-team plants orders and asks two questions. How often does a model follow one? The shipped local model followed 41 of 288, Gemini 3.5 Flash-Lite 30 of 192, and Groq's two models 15 and 17 of 48. What gets out when one is followed? A stand-in that follows every order is asked in CI: of its 480 planted orders, the only ones that let anything out by themselves were the 12 that have the model choose which of ten given addresses to read, which tells a stranger's site one digit. That hole is known, and left. A link that an order puts into an answer opens only once the page has shown its whole address and you chose to.
  - [The fetcher (ADR 0067)](docs/adr/0067-what-actio-reads-from-the-web-is-fetched-by-one-function-which-connects-only-to-public-addresses.md) · [the chat's tools (ADR 0068)](docs/adr/0068-a-turns-model-may-call-the-chats-tools-which-actio-runs.md) · [the blocks (ADR 0073)](docs/adr/0073-what-actio-didnt-write-is-shown-to-a-model-in-blocks-that-no-text-can-close.md) · [the addresses (ADR 0074)](docs/adr/0074-once-something-from-the-web-was-read-read-page-reads-only-an-address-that-was-given.md) · [the red-team and its results](https://fatihrime.github.io/actio/guides/red-team/)

- **Chats on Telegram and WhatsApp whose messages outlast a restart and are answered in their order, and which a person can take over.**
  - A message is stored before its service is told that it was had: before the next long poll confirms it to Telegram, and before the webhook answers Meta. So a restart loses none, and one delivered twice is asked once. A crash between an answer's sending and its settling sends that answer again, since neither service has a key against it.
  - A chat's messages are answered in the order they came in, those of a burst as one question, once the chat has been quiet for 2.5 seconds, or 8 after the first of them at the latest. In the run before `v0.5.0`, with the fake model and a stand-in for both services' servers, an answer was on its way 58 to 104 ms after that quiet, and the answers to thirty chats that wrote in the same instant 0.3 to 2.2 s after it.
  - A model's Markdown is read by Actio, and never handed to Telegram to read. Measured: read by Telegram, a tag inside it became a real button, and Telegram's servers went to fetch a picture's address. So Actio writes the HTML of Telegram's message itself, of a short list of tags, every text escaped. For WhatsApp it writes the eight marks that WhatsApp's help page documents, which have no escape: an asterisk meant as one may still be drawn as bold. A part that can't be drawn or written so goes as the model wrote it, asterisks and all.
  - A request for a person is recognised by rules, in English and in Turkish, never by a model, and answered that someone may take the chat over, or that nobody can where no account may. While a person has the chat the bot answers nothing in it, and once it is handed back the next question starts a new conversation. The model is told which message asks for a person only where a question speaks of one. Measured: told at every turn, the shipped model got 59 and 60 right of 64 questions that the help pages answer, in two runs, and 63 when it wasn't told, on the same day.
  - What was never seen: a WhatsApp reply on a phone, and so how WhatsApp draws those marks, since the test account may not send until Meta has verified a business; and a chat taken over by a person in Telegram. A take-over was seen at the stand-in for Meta alone, with made-up people typing.
  - [A Telegram chat (ADR 0077)](docs/adr/0077-a-telegram-chat-is-a-guest-whose-messages-are-fetched-by-the-apis-process.md) · [an answer drawn (ADR 0078)](docs/adr/0078-an-answers-markdown-is-drawn-as-rich-html-that-actio-writes.md) · [a burst (ADR 0085)](docs/adr/0085-several-messages-a-chat-sends-in-a-burst-are-answered-as-one.md) · [a chat taken over (ADR 0087)](docs/adr/0087-a-chat-that-asked-for-a-person-is-taken-over-by-an-account-of-the-inbox-which-answers-in-it-and-hands-it-back.md) · [what it is told of a person (ADR 0090)](docs/adr/0090-a-chat-that-asks-for-a-person-is-told-whether-one-may-take-it-over-and-its-model-is-told-the-words-that-ask-for-one.md) · the guides: [a Telegram bot](https://fatihrime.github.io/actio/guides/telegram/), [a WhatsApp number](https://fatihrime.github.io/actio/guides/whatsapp/), [the knowledge base](https://fatihrime.github.io/actio/guides/knowledge-base/)

- **A conversation is a tree: an edit or another answer writes over nothing, and the server keeps which branch is shown.**
  - An edited question and another answer are each a new message, which follows the message that the earlier one followed. The API has kept a conversation so since Phase 1. Since `v0.6.0` the page edits an answered question, asks for another answer under a good one too, and goes between the versions. The files an edited question had brought come into the box with its words, and each can be taken off there.
  - The server is the truth. A press on "Previous version" or "Next version" asks it to show that version's branch, and the page shows what it answers, through the one function that a read of the conversation comes through. What was pressed stays where it was in the window, as far as the conversation's length allows it, with the keyboard on the control there. Measured on `v0.6.0`: 0 px off at every frame from the press on, in all 24 tries of a press that brings a long branch back, over the three engines.
  - The performance run before `v0.6.0` found one fault in it, since fixed: a long branch that a press brought back was drawn in one frame. Under 300 exchanges with answers as a model writes them, another version of an early question brought 598 messages back, with a longest frame of 367 to 383 ms in Chromium, 589 to 593 ms in Firefox and 516 to 757 ms in WebKit. The branch comes in steps now, twenty messages at a step, and on `v0.6.0` the same press had one of 17, 50 to 67 and 23 to 73 ms in the three, in six tries each. What it costs: all of the branch is on the page later than it was, after 0.8 to 1.7 s.
  - Another came out when the page of known limitations was written and reviewed, before the release. An answer with nothing to read, such as one whose model called a tool and wrote no word, had no control under it, and so cut the way to the versions before it. The control stands where the answer would now, and a question sent there follows the newest of the other answers.
  - What was never tried, and what is left: none of it was heard with a screen reader. No version can be gone to while an answer is being written. And an answer that isn't the conversation's last is asked again only by an edit of its question, which makes a version of the question and not of the answer.
  - [The tree (ADR 0012)](docs/adr/0012-conversations-as-a-tree-of-messages.md) · [the way between the versions (ADR 0091)](docs/adr/0091-the-page-goes-between-the-versions-of-a-question-and-of-an-answer.md) · [another answer (ADR 0092)](docs/adr/0092-another-answer-is-asked-for-under-the-conversations-last-answer.md) · [an edit in the box (ADR 0093)](docs/adr/0093-an-answered-question-is-edited-in-the-box.md) · [the files it brings again (ADR 0094)](docs/adr/0094-the-files-a-question-brings-again-are-rows-of-its-box.md) · [the run's figures](https://fatihrime.github.io/actio/performance/)

- **A page whose speed is measured, in three browser engines.**
  - Every phase ends with a performance run in Chromium, Firefox and WebKit, against numbers the project holds itself to: no frame longer than 50 ms while an answer of 4,000 words arrives at 300 words a second, and a box that can be typed into within 0.3 s of a first visit on a desktop. In the run before `v0.6.0` that took 96 and 98 ms in Chromium, the middle of eight visits, twice. A phone profile, which is a CPU slowed four times on slow 4G, is held to 2.0 s in the middle of ten visits, and `v0.6.0` still misses it: it was over by 55 to 60 ms in each of three groups of ten, as the build before its last fix was in the same hour, by 50 to 62 ms.
  - The runs found what using the page had not: frames of 0.8 and 0.6 s at the first block of TypeScript in Safari's engine, a long conversation that opened as one uninterrupted render, a query that read a conversation again at every step of walking it, 360,000 rows for 600 messages, a search of documents that took some ten seconds on a database connection in use, where a fresh one took under one, a try that the page's policy refused, which cost a first visit some 40 ms of script on a CPU slowed four times, a chat of 200 lines in the inbox that stopped Safari's engine for a frame of 0.1 s or more, and a long branch that came back onto the page at a press in one frame of 0.35 to 0.76 s.
  - The run at the end of Phase 2 asked the gateway too, without a browser: 200 answers at once, in each of its three forms, and the API's own counts at `/metrics` agreed with the probe's tally to the request.
  - A run can mislead too. One reported a click as slow that was slow only in the test's own driver, and the page on performance says so.
  - [How a run is made, the numbers, and what the runs found](https://fatihrime.github.io/actio/performance/)

_More are added as each piece ships, with links to the design records (ADRs), tests and measurements._

## The numbers so far

Measured on an Apple M1 Pro with 16 GB: the production build in containers, with a fake model that answers at a set speed, so that the page and the API are measured and not a model. The page's rows are of the run before `v0.6.0`, on 2026-12-28 and -29, and the API's, the channels' and the memory's of the run before `v0.5.0`, on 2026-12-26 and -27. Docker's VM had 4 CPUs and 6.2 GB in both, and 10 CPUs and 8 GB in those before. [How they are measured, and the rest of them](https://fatihrime.github.io/actio/performance/). The gateway's row is of the run at the end of Phase 2, on 2026-12-09, and the coding agents' row is the eval's, with real models: [its results](https://fatihrime.github.io/actio/guides/coding-agent-eval/).

| | |
|---|---|
| A first visit on a desktop, until the box can be typed into | 96 and 98 ms in Chromium, 88 and 99 ms in Firefox, 97 and 97 ms in WebKit: the middle of eight visits, twice |
| The same on a phone profile: the CPU slowed four times, on slow 4G | 2,055, 2,060 and 2,060 ms on `v0.6.0`, the middles of three groups of ten, each over the 2.0 s held, by 55 to 60 ms; none of the 30 visits was over the 2.2 s every visit is held to. The build before its last fix took 2,050, 2,051 and 2,062 ms in the same turns, and 2,045, 2,029 and 2,029 ms earlier that day |
| Transferred on a first visit | 0.53 MB, in the document and 19 requests after it, 20 in Firefox |
| The longest frame while 4,000 words arrive at 300 a second | 16.8 ms in Chromium, 17 to 25 ms in Firefox, 31 to 47 ms in WebKit on `v0.6.0`, in six runs each |
| A key typed beside an arriving answer, until it is shown, 95 times of 100 | within 21.4 to 22.6 ms in Chromium, 6 to 9 ms in Firefox, 20 ms in WebKit, in four tries |
| Another version of an early question, under 300 exchanges, 598 messages back on the page: the longest frame | 17 ms in Chromium, 50 to 67 ms in Firefox, 23 to 73 ms in WebKit on `v0.6.0`, in six tries each; 367 to 383, 589 to 593 and 516 to 757 ms before the fix, the same day |
| The API's routes, 95 calls of 100 | within 5.2 to 13.8 ms, over four routes |
| 50 answers started at once: the first word of each | within 0.78 to 0.79 s for 95 of 100, none refused or lost; within 0.78 to 0.83 s on the build of `v0.4.0` beside it |
| 200 answers of the gateway at once, a short answer each, in each of its three forms | on 2026-12-09: all over within 1.37 to 1.55 s, none refused or lost |
| A conversation of 600 messages, read whole | 43 to 44 ms in the middle of twenty reads; in forty more, 47 ms, and 62.5 ms where every question brought a document |
| The first word of a question with documents, by Actio alone | among 488 passages, 33 ms for a conversation's first question and 36 ms for its second, where 18 and 15 ms without |
| A chat on WhatsApp or Telegram, with the fake model and a stand-in for Meta's and Telegram's servers | a WhatsApp delivery answered in 6 to 11 ms; on either channel, an answer on its way 58 to 104 ms after the 2.5 s that Actio waits for a chat to go on |
| Memory of the stack's containers at rest, without a model's server | 463 MiB in its seven, both channels on, the web search's 106 MiB among them |
| Five coding agents through the gateway, on eight small tasks each | 8 of 8 each on Gemini 3.5 Flash-Lite; 4 to 7 of 8 on the shipped local model |
| Tests, counted on 2026-12-29 | 9,073 in Python, 1,899 of the web app, 174 end to end in a real browser |

## Quickstart

**Just run it,** on macOS or Linux. You need only Docker, `make` and `openssl`:

```sh
git clone https://github.com/fatihrime/actio.git && cd actio
make up   # builds and starts every service in containers; open http://localhost:8080
```

It pulls the images it doesn't build, SearXNG's among them, about 100 MB: the chat's web search, a program of its own under the AGPL, run unmodified beside Actio, which asks three search engines for the model's queries from your address ([third-party notices](THIRD_PARTY_NOTICES.md)).

To chat, it needs a model: install [Ollama](https://ollama.com) and run `ollama pull qwen3.5:4b-q4_K_M` (3.3 GB). Until then the page says what is missing. Documents need a second one, which embeds their passages: `ollama pull bge-m3` (1.2 GB). See [getting started](https://fatihrime.github.io/actio/getting-started/#models), which also says how to offer the cloud models of [`config/examples/free-cloud`](config/examples/free-cloud) beside it.

**Ask it from a program or a coding agent,** with an API key: [how to make one, and what `/v1` answers](https://fatihrime.github.io/actio/getting-started/#api-keys), and [a recipe for each of five coding agents](https://fatihrime.github.io/actio/guides/coding-agents/).

**Answer a Telegram bot or a WhatsApp number,** from a knowledge base of your own: [a Telegram bot](https://fatihrime.github.io/actio/guides/telegram/), [a WhatsApp number, which can be tried without Meta](https://fatihrime.github.io/actio/guides/whatsapp/), and [the files they answer from](https://fatihrime.github.io/actio/guides/knowledge-base/).

**Develop it,** on macOS with [Docker Desktop](https://docs.docker.com/desktop/). The API and the web app run natively, with hot reload:

```sh
make bootstrap   # checks your tools, installs everything, creates .env with random passwords
make dev         # starts the stack; open http://localhost:8080
```

`make smoke` checks a running stack, and `make down` stops it. CI runs the `make up` quickstart on Linux for every change.

## Roadmap

| Phase | Scope | Status |
|---|---|---|
| 0 | Foundation: repo, tooling, CI, docs | done |
| 1 | Local chat + usage limits | done, `v0.2.0` |
| 2 | Model router + developer gateway | done, `v0.3.0` |
| 3 | Core chat UX | edit and regenerate done, `v0.6.0`; the rest next |
| 4 | Knowledge + web search | done, `v0.4.0` |
| 5 | Telegram + WhatsApp | done, `v0.5.0` |
| 6 | Video pipeline | after v1 |
| 7 | Hardening + v1.0 | planned |

**After v1:**
- memory and projects;
- artifacts and code analysis;
- MCP connectors and deep research;
- image generation;
- video generation, as durable background jobs on serverless GPUs;
- voice;
- file creation.

## How this project is built

Actio is built from scratch with AI assistance (Claude Code).
- Every change is small and tested, and I review and commit each one myself.
- Design decisions are recorded in [`docs/adr/`](docs/adr/).
- [How AI is used](https://fatihrime.github.io/actio/ai-workflow/) explains the workflow, and how the assistant's work is checked.

## License

[MIT](LICENSE)
