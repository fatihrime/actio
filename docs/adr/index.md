# Decisions

Each architecture decision record (ADR) captures one decision that would be hard to reverse:

- the context;
- the options weighed;
- what was chosen and why;
- how to undo it.

Facts that change over time, such as which versions are current, carry the date they were checked.

| ADR | Decision | Status |
|---|---|---|
| [0001](0001-one-app-several-process-roles.md) | One application, several process roles | Accepted |
| [0002](0002-python-workspace-with-uv.md) | A Python workspace managed by uv, on uv's own CPython | Accepted |
| [0003](0003-web-app-on-nextjs.md) | A Next.js web app in a pnpm workspace, on a pinned Node.js | Accepted |
| [0004](0004-local-development-stack.md) | A hybrid local stack: services in Docker, the apps native, Caddy in front | Accepted |
| [0005](0005-container-images.md) | Container images and the production-shaped stack | Accepted |
| [0006](0006-usage-limits-engine.md) | Usage limits: reservations in Valkey, a ledger in Postgres, a Python reference model | Accepted |
| [0007](0007-local-models-through-ollamas-native-api.md) | Local models through Ollama's native API, with silent truncation turned off | Accepted |
| [0008](0008-postgres-through-sqlalchemy-and-psycopg.md) | Postgres through SQLAlchemy and psycopg 3, with migrations as a job | Accepted |
| [0009](0009-sessions-in-the-database.md) | Sessions in the database, in a cookie bound to the host | Accepted |
| [0010](0010-accounts-with-a-password.md) | Lasting accounts with an email address and a password | Accepted |
| [0011](0011-rate-limits-as-token-buckets-in-valkey.md) | Rate limits on the open routes, as token buckets in Valkey | Accepted |
| [0012](0012-conversations-as-a-tree-of-messages.md) | Conversations as a tree of messages | Accepted |
| [0013](0013-the-models-on-offer-are-a-file.md) | The models on offer are a file | Accepted |
| [0014](0014-turns-streamed-in-the-ai-sdks-format.md) | Turns: a question, an answer streamed in the AI SDK's format, and a record of how it went | Accepted |
| [0015](0015-the-web-chat-calls-the-api-from-the-browser.md) | The web chat: the browser calls the API, and the server stays the truth | Accepted |
| [0016](0016-answers-shown-as-markdown.md) | Answers are shown as markdown, which can't act on the page or its reader | Accepted |
| [0017](0017-end-to-end-tests-on-the-real-stack.md) | End-to-end tests drive the real stack in a real browser, with a fake model | Accepted |
| [0018](0018-the-list-of-conversations-is-the-servers.md) | The list of conversations is the server's: read again, never rearranged | Accepted |
| [0019](0019-accounts-in-the-one-screen.md) | Signing up and logging in happen in the one screen, and the page forgets a session that has ended | Accepted |
| [0020](0020-usage-limits-on-turns.md) | Usage limits on turns: credits held before an answer, and the ledger written before the counters | Accepted |
| [0021](0021-usage-limits-in-the-page.md) | Usage limits in the page: the server counts, and the page learns of a limit by being refused | Accepted |
| [0022](0022-turns-that-run-apart-from-their-request.md) | Turns that run apart from their request: a stream to read along with, and a way to stop | Accepted |
| [0023](0023-answers-that-wait-their-turn.md) | Answers that wait their turn: a gate in front of a model's server, and limits on what one account runs at once | Accepted |
| [0024](0024-background-jobs-in-a-queue-in-postgres.md) | Background jobs in a queue in Postgres, through Procrastinate | Accepted |
| [0025](0025-titles-written-by-a-model.md) | Titles written by a model: once per conversation, by the worker, never over a person's | Accepted |
| [0026](0026-models-loaded-ahead-of-the-first-question.md) | A model is loaded ahead of the first question: the page asks, the API answers at once, and the load is a chat's request without messages | Accepted |
| [0027](0027-cloud-models-through-their-openai-compatible-layers.md) | Groq and the Gemini API through their OpenAI-compatible layers, by the one client, which reads what differs leniently; what a model is told about reasoning is in the models file | Accepted |
| [0028](0028-a-model-names-those-that-stand-in-for-it.md) | A model names the models that stand in for it, asked in its place before the first word or thought of an answer; the turn stays the asked model's, at its price | Accepted |
| [0029](0029-a-model-is-passed-over-for-a-request-too-large.md) | A model is passed over when a request is larger than its room, its window or what its server takes in a minute, while another model has room; a guess never refuses a turn | Accepted |
| [0030](0030-the-providers-budgets-are-counted.md) | The providers' budgets are counted in Valkey, and a model with nothing left for a request is asked after those that have budget, as is one whose provider named a wait, until it is over; when no model with room for it has any, the turn is refused for now, with how long to wait | Accepted |
| [0031](0031-a-model-that-keeps-failing-is-asked-last.md) | A model that failed half or more of its recent tries is asked after the others of its chain for a while, by a circuit breaker each process keeps; then one request tries it in its place; nothing is refused for it | Accepted |
| [0032](0032-the-reader-chooses-the-model-that-answers.md) | The reader chooses the model that answers, in a menu by the box; the browser keeps the choice for every conversation, a model that stands in at a usage limit stays on top of it, and a question names a model only when it was chosen | Accepted |
| [0033](0033-api-keys-kept-as-their-hashes.md) | API keys, made by their account in its session and shown once, kept as their hashes and found by them; revoking deletes a key, and since ADR 0042 keeps its row without its hash, the plan says how many an account may have, at every use, and a route that takes a key takes no session: `GET /api/key`, and since ADR 0034 the developer gateway's | Accepted |
| [0034](0034-the-gateway-answers-in-openais-form.md) | The developer gateway, under `/v1`, takes any API key that works and answers in OpenAI's form: the models on offer by their names in the models file, from the catalog alone, and every error as OpenAI's, chosen where the response is made, from the request's path | Accepted |
| [0035](0035-a-chat-completion-is-asked-as-a-turn-is.md) | `POST /v1/chat/completions` answers a program's messages whole, asked through the chain of models in a turn's order, its credits held and counted for the key's account at the asked model's price, run in the turns' runner and stopped when its program hangs up, and recorded in the usage ledger alone | Accepted |
| [0036](0036-a-chat-completion-is-streamed-from-its-first-piece.md) | With `stream: true`, a chat completion is streamed as OpenAI's API streams one, from its model's first piece: until then everything is a whole answer's, and what goes wrong after it is the stream's last event; the pieces wait in the process, never holding the model, and the response stops the model when it is over | Accepted |
| [0037](0037-a-chat-completions-model-may-call-its-programs-tools.md) | A chat completion's model may call its program's tools, which Actio passes on and never runs: each call handed on whole, `"none"` shows the model no tools, a call `tool_choice` requires is passed on and nothing of the answer handed on before it, `parallel_tool_calls: false` keeps the first call, and a model that can't call any is refused them | Accepted |
| [0038](0038-a-thoughts-signature-travels-with-its-call.md) | A thought's signature travels with its call: the client reads it, the gateway hands it on beside the call and takes it back there, and the client sends it back to a model the models file says wants it, a call without one with Google's stand-in on the first call of each answer; no other server's request changes | Accepted |
| [0039](0039-a-key-asks-the-gateway-only-so-often-as-its-plan-says.md) | A key asks the developer gateway only so often, as its account's plan says: `key_requests_a_minute`, each key's own token bucket in the rate limiter, taken right after a chat completion's model is found, and a key that asks faster refused with a 429 in OpenAI's form and `Retry-After` | Accepted |
| [0040](0040-a-key-has-only-so-many-chat-completions-under-way-at-once.md) | A key has only so many chat completions under way at once, as its account's plan says: `key_answers_at_once`, leases in Valkey by the request's id in a set of the key's own, taken right after its pace, renewed with the hold on its credits and given back once it is recorded, before its answer leaves; one more refused with a 429 in OpenAI's form and no `Retry-After` | Accepted |
| [0041](0041-what-a-key-spent-is-kept-on-its-row-and-the-ledger-names-the-key-that-asked.md) | What a key spent is kept on its row, and the ledger names the key that asked: a chat completion's row has the key's id, and its cost is added to the key's `spent_credits` and `spent_requests` in the database, in the transaction that writes the row; the keys' answers say it as `spent`, and the log says which key asked each request past its key's limits | Accepted |
| [0042](0042-a-revoked-keys-row-is-kept-without-its-hash.md) | A revoked key's row is kept, without its hash: revoking dates the row and empties its hash in one statement, a check constraint holds the two together, and a key is found by its hash alone; the keys that count are those not revoked, and `GET /api/keys` lists the revoked apart, the one revoked last first, 50 at the most, with what each had spent and whether there are more | Accepted |
| [0043](0043-the-gateway-answers-in-anthropics-form-on-its-messages-paths.md) | On `/v1/messages` and every path below it the gateway answers in the form Anthropic's Messages API has: every error, chosen where the response is made, from the request's path, by the API and by the proxy; and `POST /v1/messages/count_tokens` says how many tokens a request's text is by Actio's own guess, from the catalog alone, at no cost | Accepted |
| [0044](0044-a-message-is-asked-as-a-chat-completion-is.md) | `POST /v1/messages` answers a program's messages with one whole message in Anthropic's form, asked by the very body a chat completion is asked by, in its order, with its relay and its ledger, counted with the key's chat completions in one pace and one number under way; a thought is a block of its own, with no signature, `stop_sequence` is never said, and text alone, no tools until [0046](0046-a-messages-model-may-call-its-programs-tools.md), and no stream until [0045](0045-a-message-is-streamed-as-anthropics-api-streams-one-by-the-one-stream.md) | Accepted |
| [0045](0045-a-message-is-streamed-as-anthropics-api-streams-one-by-the-one-stream.md) | With `stream: true`, a message is streamed as Anthropic's API streams one, by the one stream a chat completion has, whose order is written once for both forms and whose events alone are the form's: `message_start` with the first piece and Actio's guess at what the model reads, a block for each run of pieces of one kind, `message_delta` with what was counted once the request is recorded, and after the first piece an `error` as the last event; no `ping`, no tools yet, until [0046](0046-a-messages-model-may-call-its-programs-tools.md) | Accepted |
| [0046](0046-a-messages-model-may-call-its-programs-tools.md) | A message's model may call its program's tools, by a chat completion's rules, in Anthropic's form: `tools` and `tool_choice`, an earlier answer's `tool_use` blocks and their `tool_result`s, read once for the count and a message; Anthropic's own tools refused by name; a call a block of type `tool_use` after the words, `stop_reason` `tool_use`, streamed as one block with its input whole in one `input_json_delta`; a thought's signature in the member a chat completion's call has it in | Accepted |

To record a new decision, copy the [template](0000-template.md) to the next free number.
