# The knowledge base

An installation can have a knowledge base: documents of its own, which belong to no account, and which the channels' chats are answered from, today the [Telegram bot](telegram.md)'s and the [WhatsApp number](whatsapp.md)'s. Each question a chat sends is searched among them, as a question in the page is searched among the documents its conversation brought, and its model is shown the passages found and told to answer from them. A support desk's help pages are what it is for. See [ADR 0080](../adr/0080-an-installations-knowledge-base-is-documents-of-no-account-which-a-channels-chats-are-answered-from.md).

## Load it, see it, empty it

```sh
make knowledge dir=evals/retrieval/kb/velora   # replace it with the files of a folder
make knowledge                                 # say what it holds
make knowledge args=--none                     # empty it
```

Each runs where the API runs: while `make up` runs the stack, in the API's container, a folder handed to a container of its own, read-only; otherwise on the database of `make dev`. A folder that isn't there is refused before anything is asked.

**A load replaces the whole knowledge base:** whatever it held is deleted, and the folder's files are kept in its place. `make knowledge` says how many documents it holds and how many passages, then a line a document: its state, its passages and its name. A document is `waiting` until the worker has read it, `embedding` while its passages are turned into vectors, and `ready` once they all are; one that is `failed` says why, as an upload does.

## Which files are read

- **Every file under the folder,** at any depth, but those whose name begins with a dot, and everything in a folder whose name does, as `.git`. A symbolic link is passed over, never followed.
- **In the order of their paths,** each named by its file's name alone, without its folders: two pages called `returns.md` in `en/` and in `tr/` are two documents of that name.
- **PDF files, Word files (`.docx`), and text in UTF-8,** Markdown among it, told by their bytes, never by their names; 10 MB at the most each, 100 files at the most in all, and 100 MB together: a load holds them all at once.
- **A load is refused whole,** and the knowledge base is left as it was, for a folder that isn't one, one that holds no such file, more than 100 of them or more than 100 MB, and for a file that is empty, too large, of another kind, or whose name is nothing once made one line. The line says which file, by its path under the folder, and why.

## What it needs

- **The worker,** which reads and embeds what is loaded: `make up` runs it in a container of its own, and `make dev` inside the API's process.
- **A model that embeds texts,** under `[embeddings]` in `config/models.toml`: the shipped file names `bge-m3`, on Ollama (`ollama pull bge-m3`, 1.2 GB). Without one a load is refused, since nothing loaded would ever be `ready`.

## What a chat is answered from

- **The `ready` documents alone.** Right after a load, the chats are answered from those that are ready already, or from none, until the worker is done: a document of 10,000 short passages, the most one has, was ready after 4.6 minutes on the development machine.
- **The passages found for the question,** six at the most, by its words and by its meaning, the question searched together with the three before it in its chat, as in the page. They stand before the question in what its model is sent, as passages of the help pages of whom the bot answers for ([`ACTIO_CHANNELS_ANSWER_FOR`](telegram.md#say-whom-the-bot-answers-for)), and its model is told to answer from them in its own words, never mentioning a passage or its number, since the person can't see them, to say that it doesn't have that information when they don't answer a question about their subject, and to answer in the question's language. See [ADR 0081](../adr/0081-a-channels-model-is-told-whom-it-answers-for-and-of-its-passages-in-a-chats-words.md).
- **When the question can't be looked up,** the model that embeds being away or too slow, the chat is told "What you asked can't be looked up right now. Try again in a moment.", and the question isn't answered without the knowledge base. Should the models file name no model that embeds once documents are loaded, the chat is told that this installation can't answer from documents.
- **The page's chat never is:** a conversation in the page is answered from the documents its own questions brought, and from none of the knowledge base's.

No account sees the knowledge base: no list of documents in the page shows it, and no request of an account's reads, deletes or brings one of its documents. The worker's job that clears away the documents no question brought an hour after their upload leaves these alone: they go with the next load, or with `make knowledge args=--none`.

## Velora Cycles, the example

`evals/retrieval/kb/velora/` holds the help pages of Velora Cycles, a bicycle maker that doesn't exist: five pages in English, in `en/`, and the same five in Turkish, in `tr/`, about its models, the warranty and returns, service, orders and delivery, and its e-bikes. They are the retrieval eval's knowledge base, on which the search and what a model is told were measured ([the retrieval eval](retrieval-eval.md)). With them loaded, ask the bot when a Velora bicycle can be returned, or the same in Turkish.

## What it doesn't do yet

- **hand a chat to a person by itself:** a chat that asks for one is told whether someone may take it over, and a person of the installation takes it in [the inbox](telegram.md#the-inbox-the-chats-that-asked-for-a-person), which nothing tells anybody to look at;
- **send its sources:** the model is told to name no passage and no number, and nothing says which page an answer came from;
- **call its documents anything but help pages:** a chat's model is told they are help pages, whatever they are;
- **load only what changed:** every load reads and embeds every file again;
- **hold more than one knowledge base:** one for the whole installation, never one for a single bot or channel;
- **bound its size by passages:** nothing but the 100 files and their 100 MB does, and a question is compared with every passage of them;
- **change what a chat may spend:** a chat is a guest on the guests' plan, and a question shown passages costs more credits than one shown none;
- **be loaded or seen from the page:** the command is the only way.
