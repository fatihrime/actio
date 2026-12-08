# Actio

Actio is a self-hostable, local-first AI platform. It will combine:

- a chat assistant that runs on local models through Ollama, with cloud models as an option;
- a gateway compatible with OpenAI's and Anthropic's APIs, so coding agents can use the same models;
- usage limits inspired by Claude's, whose correctness is tested.

!!! info "Status: Phase 1 of 7 is done (v0.2.0), local chat and usage limits"

    The chat works on a local model: `make up`, open the page, and ask. Answers are formatted, conversations are kept and listed, and a guest can sign up. Every answer is held to [usage limits](getting-started.md#usage-limits), counted by a [tested engine](reference/quota.md), and the page shows how much is used and what to do at a limit. An answer is [written to its end](adr/0022-turns-that-run-apart-from-their-request.md) whether or not its page stays open, and a page that comes back to it, after a reload or from another window, reads along. Answers [wait their turn](adr/0023-answers-that-wait-their-turn.md) for a local model that writes one at a time, and an account has only so many being written at once. Phase 2 comes next, the model router and the developer gateway; see the [roadmap](https://github.com/fatihrime/actio#roadmap).

## Where to start

- **[Getting started](getting-started.md):** run Actio with one command, or set it up for development.
- **[Coding agents](guides/coding-agents.md):** recipes for running a coding agent, Claude Code, Aider, Continue, Cline or Codex, on Actio's models through the developer gateway, each with what doesn't work.
- **[The coding-agent eval](guides/coding-agent-eval.md):** each of those agents run by its recipe on eight small tasks, scored by tests it never sees, with what each task cost.
- **[Architecture](architecture.md):** how the pieces fit together, today and as planned.
- **[Development](development.md):** the toolchains, checks, tests and conventions.
- **[Performance](performance.md):** the numbers the page and the API are held to, how they are measured, and what the measuring has found.
- **[Known limitations](known-limitations.md):** what Actio is known to do badly, slowly, roughly or not at all, in the chat, with its models, at the developer gateway, in an installation and with the coding agents, and what was never tried, each with the decision record that holds it, where one does.
- **[How AI is used](ai-workflow.md):** how an AI assistant helps build Actio, and how its work is checked.
- **[Decisions](adr/index.md):** the architecture decision records, with the options weighed for each.
