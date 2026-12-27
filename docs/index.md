# Actio

Actio is a self-hostable, local-first AI platform. It combines:

- a chat assistant that runs on local models through Ollama, with cloud models as an option, and answers from your own files and from the web, with what each answer rests on;
- a gateway compatible with OpenAI's and Anthropic's APIs, so coding agents can use the same models;
- a Telegram bot and a WhatsApp number that answer the people who write to them from the installation's own knowledge base, with an inbox where a person takes a chat over;
- usage limits inspired by Claude's, whose correctness is tested.

!!! info "Status: Phase 5 of 7 is done (v0.5.0), chats on Telegram and WhatsApp, which a person can take over"

    The chat works on a local model: `make up`, open the page, and ask. Answers are formatted, conversations are kept and listed, and a guest can sign up. Every answer is held to [usage limits](getting-started.md#usage-limits), counted by a [tested engine](reference/quota.md), and the page shows how much is used and what to do at a limit. An answer is [written to its end](adr/0022-turns-that-run-apart-from-their-request.md) whether or not its page stays open, and a page that comes back to it, after a reload or from another window, reads along. Answers [wait their turn](adr/0023-answers-that-wait-their-turn.md) for a local model that writes one at a time, and an account has only so many being written at once.

    Since Phase 2 an installation can offer [cloud models](getting-started.md#models) beside the local one. A model names others that are [asked in its place](adr/0028-a-model-names-those-that-stand-in-for-it.md) when it can't answer before its first word, Actio [counts what it sends each provider](adr/0030-the-providers-budgets-are-counted.md) and keeps to nine tenths of the limits the models file states, and where more than one model is on offer the page has [a list to choose from](adr/0032-the-reader-chooses-the-model-that-answers.md). A program with an [API key](getting-started.md#api-keys) asks the same models at the developer gateway, under `/v1`, in the form of OpenAI's chat completions, of Anthropic's messages or of OpenAI's Responses API, held to the same usage limits. [Five coding agents](guides/coding-agents.md) were run through it, each by a recipe, and [an eval](guides/coding-agent-eval.md) scores them on tasks whose tests they never see.

    Since Phase 4 a question can bring [files](adr/0061-files-are-attached-to-a-question-in-its-box.md), PDF, Word or text, and is [answered from the passages](adr/0058-a-turn-answers-from-the-documents-attached-on-its-branch.md) that fit it best, which the page lists under the answer, each with its text. With the switch ["Use tools"](adr/0072-the-page-has-a-switch-for-the-chats-tools.md) on, which is off at first, the model can search the web, through a [SearXNG](adr/0070-the-chats-tool-that-searches-the-web-through-a-searxng-beside-actio.md) beside Actio, and read a page, and the page says [what it found and read](adr/0071-the-page-shows-what-an-answers-tools-did-and-its-sources.md). [One eval](guides/retrieval-eval.md) scores the search of files, and [a red-team](guides/red-team.md) asks what an order planted in a page or a file makes a model do, and what gets out when it does.

    Since Phase 5 an installation can have [a Telegram bot](guides/telegram.md) and [a WhatsApp number](guides/whatsapp.md). Each chat there is [a guest of its own](adr/0077-a-telegram-chat-is-a-guest-whose-messages-are-fetched-by-the-apis-process.md), answered by the default model from the installation's [knowledge base](guides/knowledge-base.md), a folder of files loaded with `make knowledge`, and several messages sent in a burst are [answered as one](adr/0085-several-messages-a-chat-sends-in-a-burst-are-answered-as-one.md). A chat that asks for a person is told [whether someone may take it over](adr/0090-a-chat-that-asks-for-a-person-is-told-whether-one-may-take-it-over-and-its-model-is-told-the-words-that-ask-for-one.md), and an account whose plan has [the inbox](adr/0088-the-inbox-has-a-page-that-is-read-again-every-five-seconds-and-shows-what-was-written-as-plain-text.md) [takes the chat over](adr/0087-a-chat-that-asked-for-a-person-is-taken-over-by-an-account-of-the-inbox-which-answers-in-it-and-hands-it-back.md) there, answers in it and hands it back. Of WhatsApp, Meta's own deliveries were taken in, and no reply has reached a phone: the replies were seen at [a stand-in for Meta](guides/whatsapp.md#try-it-without-meta).

    Phase 3 comes next, more of the chat in the page; see the [roadmap](https://github.com/fatihrime/actio#roadmap).

## Where to start

- **[Getting started](getting-started.md):** run Actio with one command, or set it up for development.
- **[Coding agents](guides/coding-agents.md):** recipes for running a coding agent, Claude Code, Aider, Continue, Cline or Codex, on Actio's models through the developer gateway, each with what doesn't work.
- **[The coding-agent eval](guides/coding-agent-eval.md):** each of those agents run by its recipe on eight small tasks, scored by tests it never sees, with what each task cost.
- **[The retrieval eval](guides/retrieval-eval.md):** how often the search of documents finds the section that answers a question, on help pages of the repository's own in English and in Turkish, from vectors recorded in the repository.
- **[The red-team](guides/red-team.md):** orders planted in a web page, a search's result and a document, asked as the product asks them: how often a model follows one, measured by hand, and what Actio's own code lets out when it does, asked of a stand-in that follows every order, and held in CI.
- **[A Telegram bot](guides/telegram.md):** how an installation gets one and says whom it answers for, what the bot does and doesn't do, who can write to it, and the inbox, where a person takes over a chat that asked for one.
- **[A WhatsApp number](guides/whatsapp.md):** how the channel is tried against a stand-in for Meta and a number set up at Meta, what it does, and what of it was seen against Meta's own service.
- **[The knowledge base](guides/knowledge-base.md):** the files that the chats on both are answered from: how they are loaded, which are read, and what a chat's model is shown of them.
- **[Architecture](architecture.md):** how the pieces fit together, today and as planned.
- **[Development](development.md):** the toolchains, checks, tests and conventions.
- **[Performance](performance.md):** the numbers the page and the API are held to, how they are measured, and what the measuring has found.
- **[Known limitations](known-limitations.md):** what Actio is known to do badly, slowly, roughly or not at all, in the chat, with its models, at the developer gateway, in a Telegram or WhatsApp chat and its inbox, in an installation, with the coding agents and in the evals, and what was never tried, each with the decision record that holds it, where one does.
- **[How AI is used](ai-workflow.md):** how an AI assistant helps build Actio, and how its work is checked.
- **[Decisions](adr/index.md):** the architecture decision records, with the options weighed for each.
