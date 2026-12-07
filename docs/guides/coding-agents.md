# Coding agents

A coding agent is a program that asks a model what to do next, runs the tools the model calls, such as reading a file, editing it or running a command, and sends the results back, until the task is done. The developer gateway, under `/v1`, answers in the form of OpenAI's API and in the form of Anthropic's, which such agents speak. This page has a recipe for each agent that was run on this installation's models through it.

Every recipe needs:

- **The stack running,** with `make up` or `make dev`, at <http://localhost:8080>.
- **An account on the plan `dev`, and an API key it made,** as [API keys](../getting-started.md#api-keys) says. Where a command here has `act_…`, put the key there.
- **The name of the model to ask,** as the gateway lists them:

    ```sh
    curl --silent --write-out '\n' --header 'Authorization: Bearer act_…' http://localhost:8080/v1/models
    ```

Each recipe says what was run, with which version of the agent, on which day, and what doesn't work.

Every answer is counted against the usage limits of the key's account, whichever agent asked: see [What it costs](#what-it-costs), under Claude Code. In the looks of Aider, Continue and Cline, below, one key's 140 counted requests, to three models, came to 51,268 credits, and none of their requests was refused for its form.

## Claude Code

Claude Code, Anthropic's coding agent, speaks Anthropic's Messages API, and can be pointed at another server that speaks it: the gateway answers `POST /v1/messages` and `POST /v1/messages/count_tokens` in that form (see [A question, as Anthropic's API answers one](../getting-started.md#a-question-as-anthropics-api-answers-one)). Anthropic's documentation says that it doesn't support routing Claude Code to models that aren't Claude's, through any gateway: <https://code.claude.com/docs/en/llm-gateway>. What follows is what was seen with Claude Code 2.1.337, on macOS, on 2026-12-06, with the variables below, which a later version may do differently.

### The variables

| Variable | What it does here |
|---|---|
| `ANTHROPIC_BASE_URL=http://localhost:8080` | Where Claude Code sends its requests. It adds `/v1/messages` itself. |
| `ANTHROPIC_AUTH_TOKEN=act_…` | The API key, which Claude Code sends as `Authorization: Bearer`. A Claude Code that is logged in to Claude sends the key all the same, and its requests go to the gateway. |
| `ANTHROPIC_MODEL=standard` | The model's name, as `GET /v1/models` lists it. Without it Claude Code names one of Claude's models, `claude-opus-5-5` in the look, which is the 404 "No model is called that". |
| `CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS=1` | Claude Code sends nothing that rests on Anthropic's own pre-release features, its experimental betas. What is below was seen with it, unless a sentence says that the betas were on. |
| `CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1` | Optional. Claude Code's documentation says it turns off its updates, telemetry and error reports. Without it Claude Code also asks the gateway `HEAD /api/hello` when it starts, which is a 404 there, and goes on. |

```sh
export ANTHROPIC_BASE_URL=http://localhost:8080
export ANTHROPIC_AUTH_TOKEN=act_…
export ANTHROPIC_MODEL=standard
export CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS=1
export CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC=1
```

### With the shipped local model

The shipped model, Qwen 3.5 4B, has a window of 8,192 tokens. Claude Code's whole first request is far more than that, 78 kB, with 21 tools. It is refused, 400, "These messages are too long for the model. Send fewer, or shorter ones.", which Claude Code shows as `API Error: 400 …`.

Its bare mode fits: `claude --bare` offers the model three tools, `Bash`, `Edit` and `Read`, in a first request of about 4.2 kB, which the gateway guessed at 1,374 tokens. Its documentation says bare mode skips hooks, skills, MCP servers, its memory and `CLAUDE.md`.

```sh
claude --bare
```

That starts a session to type into. In print mode, the task of the look, in a folder whose `calc.py` has an `add` that subtracts:

```sh
claude --bare -p "calc.py has a bug: add should add its two numbers. Fix it, then run: python3 -c 'import calc; print(calc.add(2, 3))' and tell me what it printed." --permission-mode acceptEdits --allowedTools "Read" "Edit" "Bash(python3:*)"
```

**Seen,** on an M1 Pro with 16 GB, the model on Ollama 0.40:

- **In print mode:** a one-word greeting in 2.8 s. The task above, run three times as it is written here, was done each time, in 14.7 to 16.1 s, the file fixed and the answer "5". Run once more through a server that wrote its requests down, it took four of them, of 4.3 to 6.1 kB, the model calling `Read`, `Edit` and `Bash` in turn.
- **Typed:** a greeting in 2 s, and the fix alone ("calc.py has a bug: add should add its two numbers. Fix it.") in 11 s, made without a question (see [Permissions](#permissions)). The session's title is one more request to the model, which was answered, and the command `/context` asks the gateway to count the conversation, in three requests, each answered.

**Leave the model's window as Claude Code takes it.** At its start Claude Code says that it doesn't recognize the model and assumes a window of a million tokens, and where its documentation says how to set the window. For this model, setting it doesn't help. Told the real sizes, `CLAUDE_CODE_MAX_CONTEXT_TOKENS=8192` and `CLAUDE_CODE_MAX_OUTPUT_TOKENS=4096`, Claude Code summarizes the conversation by itself, by asking the model, and this window is too small for that: the task above, in print mode, ended after 149 s with nothing fixed and "Autocompact is thrashing"; and in a typed session, with the experimental betas on, it asked for a summary before each later prompt, 37 s and 46 s a summary. Without the two variables a session goes on until its conversation outgrows the window. After the model read a file of 1,200 lines, the next request, 42 kB, was the 400 above, three times, and Claude Code showed it with its own advice to start a new session.

So the shipped model shows that it works, and a session of real work wants a model with a larger window.

### With a model that has room: the cloud example

The cloud example, `config/examples/free-cloud` (see [Models](../getting-started.md#models) for how to use it), offers `gemini-lite`, Gemini 3.5 Flash-Lite, with a window of 1,048,576 tokens. There Claude Code runs whole, without `--bare`:

```sh
export ANTHROPIC_MODEL=gemini-lite
claude -p "calc.py has a bug: add should add its two numbers. Fix it, then run: python3 -c 'import calc; print(calc.add(2, 3))' and tell me what it printed." --permission-mode acceptEdits --allowedTools "Read" "Edit" "Bash(python3:*)"
```

**Seen,** on a free account: the same task, run twice, done in 7.5 s and in 9.8 s, in four requests each. In the run that was looked at request by request they were of 78 to 81 kB, with 21 tools, each answered within 2.5 s: the first read 18,479 tokens by the provider's count, and each later one 2,304 to 2,575 beside about 16,270 that the provider read from its cache. The example's file states that account's limits for the model, 15 requests a minute and 500 a day.

The Gemini API's models give a signature of their thought with a call, and want it back with the call. The gateway's answer carries it beside the call, but with its experimental betas off Claude Code sends each earlier call back without it. The gateway's client then sends the first call of each earlier answer with the stand-in Google documents in its place ([ADR 0038](../adr/0038-a-thoughts-signature-travels-with-its-call.md)), and the task above ran so. With the betas on, the signatures came back with the calls.

The example's Groq models have room for 8,000 tokens a minute, less than one such request. Asked for `groq-large`, the request was passed over to `gemini-lite`, which stands in for it, and the answer's `model` said so; `groq-small`, which nothing stands in for, was the 400 "These messages are too long for the model".

### What it costs

Every answer is counted against the usage limits of the key's account, as any message is. In the web page, the account's **API keys** say what the key has spent, and so does `GET /api/key` (see [API keys](../getting-started.md#api-keys)). In the looks, one key's 66 counted requests, to both models, came to 50,067 credits, of the 1,500,000 that the shipped plan `dev` gives a session of five hours.

### Permissions

Claude Code 2.1.337 starts a new installation in its auto mode, which, as it says at its start, checks each call of a tool for risky actions, runs the ones it assesses as lower-risk, and blocks the rest. Through the gateway its check can't be had:

- **What it took for lower-risk ran:** typed, through the gateway, the fix of `calc.py`, an edit in the session's own folder, was made without a question.
- **What needs the check isn't run.** For the check Claude Code makes requests of its own, of 145 kB, which name one of Claude's models, `claude-sonnet-5` in the look, whatever `ANTHROPIC_MODEL` says. At the gateway that is the 404 "No model is called that". Against a stand-in server that answered so, a command that piped a download into a shell was asked about four times and then not run: "auto mode's check had no usable answer".

`claude --bare --permission-mode default` asks the person before each edit and each command instead: in a typed look through the gateway, with the experimental betas on, it asked before the edit, and made it at a yes.

### What doesn't work

- **Images.** When the model reads an image file, the next request holds the image in the tool's result, and is refused, 400, "Only text is taken in a tool's result here…". Seen through the gateway with the local model: Claude Code tried three times, each the same 400, and then showed the error with its own advice to start a new session. The conversation holds the image from then on, so a new session is the way out.
- **Web search.** Claude Code's `WebSearch` makes a request of its own that offers one of Anthropic's own tools, of type `web_search_20250305`, which the gateway refuses by name. Claude Code hands the model the refusal as the tool's result, marked as an error, and the session goes on: seen against a stand-in server that answered in the gateway's words, the request itself one of the tests' fixtures (below). Bare mode doesn't offer the tool.
- **Auto mode's check:** see [Permissions](#permissions), above.
- **A session without `CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS=1`** works too, with three differences that were seen:
    - Claude Code offers a tool `ToolSearch`, and holds other tools back. Gemini called it first, and its result is made of references to tools, which only Anthropic's servers read: the gateway refused it, twice, and Claude Code then went on by itself without them, its later requests answered, each earlier call sent back with its signature. So the variable saves the detour, at the price of the signatures (see [With a model that has room](#with-a-model-that-has-room-the-cloud-example), above).
    - A typed session's title is asked in JSON's form, which the gateway refuses, 400 (see "Not done" under [A question, as Anthropic's API answers one](../getting-started.md#a-question-as-anthropics-api-answers-one)). The session shows nothing of it, and has no title of the model's; the refusal costs nothing, not even of the key's pace.
    - In auto mode each request of a prompt carries a member `safeguards`, for a check that Anthropic's servers make, with the session's folders, the home folder and an identity of the machine's user. The gateway passes it over, as any member it doesn't know, and hands the model nothing of it; and at a command that needed the check, against a stand-in server, Claude Code said itself that auto mode can't check actions in this session, and waited for the person.
- **A model that can't reason.** Claude Code asks every model to reason, `thinking` of type `adaptive`, and the gateway refuses that for a model that can't, 400, "`thinking`: This model can't reason before it answers: …". `MAX_THINKING_TOKENS=0` makes Claude Code leave `thinking` out.
- **A model whose window is smaller than the request:** see [With the shipped local model](#with-the-shipped-local-model), above.

### How this was looked at

A server stood between Claude Code and the gateway, or in the gateway's place, and wrote down each request and its answer. Fourteen of those requests, with Anthropic's texts and who the machine's user is taken out, are the tests' fixtures, in `apps/api/tests/fixtures/gateway/claude_code/`, which `apps/api/tests/test_messages_claude_code.py` holds to what the gateway does with each: a change to the gateway that would refuse what Claude Code sends fails a test.

## Aider

Aider speaks OpenAI's API: it asks the gateway `POST /v1/chat/completions` alone (see [A question, as OpenAI's API answers one](../getting-started.md#a-question-as-openais-api-answers-one)), and offers the model no tools. The model writes the file's new text in its answer, and Aider edits the file itself, and commits the change. What follows is what was seen with Aider 0.86.2, installed with `uv tool install --python 3.12 aider-chat`, on macOS, on 2026-12-07, with the lines below, which a later version may do differently.

**What to set:** the gateway's address and the key.

```sh
export OPENAI_API_BASE=http://localhost:8080/v1
export OPENAI_API_KEY=act_…
```

With an address in `OPENAI_API_BASE`, Aider given `--model openai/<name>` asks the gateway for the model `<name>`. A name the gateway doesn't offer is Aider's "litellm.NotFoundError: OpenAIException - No model is called that. GET /v1/models lists them." A session to type into, in a folder that is a git repository, with the file to work on:

```sh
aider --model openai/standard --no-show-model-warnings calc.py
```

Aider doesn't know a model of the models file by its name. Without `--no-show-model-warnings` it says at each start "Warning for openai/standard: Unknown context window size and costs, using sane defaults.", and with `--yes-always`, as the task's command below has it, it then opens the address of its documentation's page on such warnings. Telling Aider the model's sizes is optional, in a file `.aider.model.metadata.json` in the folder: with it, Aider gave no warning without the flag, and named the sizes when a file was too large for the model (see "What doesn't work", below).

```json
{
  "openai/standard": {
    "max_input_tokens": 8192,
    "max_output_tokens": 4096,
    "input_cost_per_token": 0,
    "output_cost_per_token": 0,
    "litellm_provider": "openai",
    "mode": "chat"
  }
}
```

**With the shipped local model,** the task of the look, in print mode, in a git repository whose `calc.py` has an `add` that subtracts:

```sh
aider --model openai/standard --no-show-model-warnings --yes-always --message "calc.py has a bug: add should add its two numbers. Fix it." calc.py
```

**Seen,** on an M1 Pro with 16 GB, the model on Ollama 0.40:

- **In print mode:** the task above, run three times as it is written here, was done each time, in 10.0 s, 6.3 s and 6.1 s: the file fixed, and committed with a message the model wrote, "fix: correct the add function to return the sum instead of the difference". At its start Aider said "Model: openai/standard with whole edit format", and the model's answer was the file's name and the whole file again; Aider said "Tokens: 745 sent, 19 received." Run once more through a server that wrote its requests down, it took two requests, each answered: the edit, 3,475 bytes, streamed, with `temperature` 0 and ten messages, Aider's instructions of 1,155 characters, then its own examples, a question and an answer in turn, the last question with the file; and the commit's message, 1,182 bytes, asked whole, with `temperature` 0.
- **Typed:** at its first start in a folder Aider asked "Add .aider* to .gitignore (recommended)?", and at a version's first run "Would you like to see what's new in this version?". After those, the fix typed in was made and committed, in two requests answered within 0.9 s and 0.5 s.
- **`--yes-always`** has Aider answer its own questions with yes: it added `.aider*` to `.gitignore`, and opened the address of its release notes. The look had a stand-in in the browser's place, which printed each address Aider opened.
- **With the file `.aider.model.metadata.json`** above, and without `--no-show-model-warnings`: no warning, and the task as written in 6.0 s, in the same two requests.

**With the cloud example,** `config/examples/free-cloud` (see [Models](../getting-started.md#models) for how to use it), the task's command asks another model:

```sh
aider --model openai/gemini-lite --no-show-model-warnings --yes-always --message "calc.py has a bug: add should add its two numbers. Fix it." calc.py
aider --model openai/groq-small --no-show-model-warnings --yes-always --message "calc.py has a bug: add should add its two numbers. Fix it." calc.py
```

**Seen,** on a free account of each provider: with `gemini-lite` twice, in 9.0 s and 5.7 s, and with `groq-small` twice, in 8.0 s and 5.4 s, each time the file fixed and committed. Through the server between, `gemini-lite` answered the two requests within 1.5 s and 0.6 s, and `groq-small` within 0.5 s and 0.6 s. One more run on `gemini-lite` took 33.2 s: it came right after two other agents' tasks, and the account's 15 requests a minute at the Gemini API were reached. The Gemini API refused the request for the commit's message; the gateway answered that request 503, and the same request sent again 429, its refusal for now, with a wait of about 26 s by the gateway's log. Aider waited, sent it again, and committed.

**What doesn't work:**

- **A file larger than the model can write again.** With this model Aider said "whole edit format" at its start, and had the model write the whole file again. So with the shipped model a file has to fit the model's window, 8,192 tokens, beside the question, and to be written again within the model's longest answer, 4,096. Handed a file of 1,200 lines, 17,780 bytes, and asked to change one line, Aider sent 22,403 bytes, about 6,115 tokens by its own count. The gateway answered, and the answer ended when the model's window was full, `finish_reason` `length`, after about 366 tokens. Aider applied nothing and committed nothing, and said "Model openai/standard has hit a token limit!" with "Input tokens: ~6,115 of 0 -- possibly exhausted context window!"; with the metadata file it said "~6,115 of 8,192" and "Output tokens: ~366 of 4,096".

**How this was looked at:** the task's two requests, written down by the server between and with Aider's texts taken out, are the tests' fixtures `aider_edit.json` and `aider_commit.json`, in `apps/api/tests/fixtures/gateway/coding_agents/`, which `apps/api/tests/test_gateway_coding_agents.py` holds to what the gateway does with each.

## Continue

Continue's command-line tool, `cn`, from the npm package `@continuedev/cli`, speaks OpenAI's API: it asks the gateway `POST /v1/chat/completions` alone, with the model's tools as functions, the requests of a task streamed and their usage asked for (`stream_options.include_usage`). It needs no account of Continue's: with `--config` and a file, it ran without logging in. What follows is what was seen with version 1.5.47, on macOS, on 2026-12-07, with the lines below, which a later version may do differently.

**What to set:** a file, `~/actio.yaml`, that names the gateway's address and the model:

```yaml
name: Actio
version: 1.0.0
schema: v1
models:
  - name: standard
    provider: openai
    model: standard
    apiBase: http://localhost:8080/v1
    apiKey: ${{ secrets.ACTIO_API_KEY }}
```

The file names the key as `${{ secrets.ACTIO_API_KEY }}`, which `cn` read from the environment variable of that name, so that the file holds no key. Then `cn --config ~/actio.yaml` starts a session to type into:

```sh
export ACTIO_API_KEY=act_…
cn --config ~/actio.yaml
```

A name the gateway doesn't offer is `{"status":"error","message":"404 No model is called that. GET /v1/models lists them."}`, and `cn` ends with status 1.

**With the shipped local model,** the task, in print mode:

```sh
cn --config ~/actio.yaml -p "calc.py has a bug: add should add its two numbers. Fix it, then run: python3 -c 'import calc; print(calc.add(2, 3))' and tell me what it printed." --allow Edit --allow Write
```

With `--allow Edit --allow Write` the model is offered `Edit` and `Write` too, eleven tools. Without them, print mode offered nine, neither `Write` nor `Edit`, and ran `Bash` without a question: the model edited the file with `sed` through `Bash`, and the task was done in 11.8 s, in five requests, with a `calc.py.bak` left beside the file.

**Seen,** on an M1 Pro with 16 GB, the model on Ollama 0.40:

- **In print mode:** the task above, run three times as it is written here, was done each time, in 12.8 s, 13.0 s and 13.6 s, the file fixed and "5" in the answer. Run once more through a server that wrote its requests down, it took four requests of 7.7 to 9.2 kB, with eleven tools, the model calling `Read`, `Edit` and `Bash` in turn. Each earlier answer came back with its call, its `content` `""` when it had no words, and each result as a message of the role `tool`. A greeting, in print mode, was one request of 5,641 bytes with nine tools, answered after 7.3 s, whose usage said 1,620 tokens read.
- **Typed:** a greeting was answered after 4.9 s, in a request with ten tools. The session's title is one more request, not streamed, of 16 tokens at the most (`max_tokens`), answered in 0.5 s. At the fix, Continue asked before it ran a command ("Would you like to continue?", with "Continue", "Continue + don't ask again" and "No, and tell Continue what to do differently"), and the look ended there.

**With the cloud example:** the same file with `gemini-lite` in the place of `standard`, both times, and the same command.

**Seen,** on a free account of each provider: with `gemini-lite` twice, in 4.4 s and 4.5 s, the answer "5". Through the server between it took five requests of 6.1 to 8.7 kB, each answered within 0.9 s, the model calling `List`, `Read`, `Write` and `Bash`. The Gemini API's models give a signature of their thought with a call: each of the gateway's answers carried it beside the call, and Continue sent each earlier call back with it. With `groq-small`, whose budget in the example is 8,000 tokens a minute, through the server between: three requests were answered; the fourth was refused for now, 429 with `Retry-After: 2`, sent again by `cn` after the wait, and answered; the next was refused with `Retry-After: 15`, and answered after that wait. The task was done, in 19.9 s.

**What doesn't work:**

- **A file larger than the shipped model's window.** Asked to read the file of 1,200 lines, Continue's fourth request, 27.5 kB, was the 400 of a request too long for the model, and `cn` printed `{"status":"error","message":"400 These messages are too long for the model. Send fewer, or shorter ones."}` and ended with status 1.

**How this was looked at:** four of its requests, written down by the server between and with Continue's texts taken out, the task's first and last on the shipped model, its last on `gemini-lite` and a typed session's title, are the tests' fixtures `continue_first.json`, `continue_loop.json`, `continue_loop_signed.json` and `continue_title.json`, in `apps/api/tests/fixtures/gateway/coding_agents/`, which `apps/api/tests/test_gateway_coding_agents.py` holds to what the gateway does with each.

## Cline

Cline's command-line tool, `cline`, from the npm package `cline`, speaks OpenAI's API: it asks the gateway `POST /v1/chat/completions` alone, with four tools as functions, `read_files`, `run_commands`, `editor` and `submit_and_exit`, `tool_choice` `"auto"`, streamed and its usage asked for. Each request holds its instructions, a `system` message of 4,573 to 4,581 characters in the looks, then the prompt, and a second `user` message of Cline's own. What follows is what was seen with version 3.0.76, on macOS, on 2026-12-07, with the lines below, which a later version may do differently.

**What to set:** Cline is set up by its own `cline auth`, which keeps the key in its own folder (its help says of its configuration "(default: ~/.cline)"), and answered "Provider configured: openai-compatible (standard)". Then a prompt given on the command line is a task:

```sh
cline auth -p openai -k act_… -m standard -b http://localhost:8080/v1
cline "calc.py has a bug: add should add its two numbers. Fix it, then run: python3 -c 'import calc; print(calc.add(2, 3))' and tell me what it printed."
```

A name the gateway doesn't offer is Cline's "error: No model is called that. GET /v1/models lists them. (Request ID: …)", where the id is the one the gateway's answer said in `x-request-id`.

**Without a question:** its help says of a prompt given on the command line: "Runs in yolo mode by default; pass --auto-approve false (or --act/--plan) to opt out.", and of yolo: "Auto-approve a limited tool set for unsupervised runs (benchmarks, CI). DANGEROUS: use only in sandboxed environments." In the looks it edited the file and ran the command without a question.

**With the shipped local model,** the second line above is the task of the look, in a folder whose `calc.py` has an `add` that subtracts.

**Seen,** on an M1 Pro with 16 GB, the model on Ollama 0.40:

- **The task as written,** run three times, the task's line alone: in 20.3 s, 16.7 s and 16.8 s, the file fixed, the command run and "5" reported. Through the server between it took five requests of 13.6 to 15.7 kB, the model calling `read_files`, `editor` and `run_commands`, then answering in words, then calling `submit_and_exit`. A greeting's request was 13.5 kB, and the answer's usage said 2,991 tokens read.
- **With reasoning,** `cline --thinking medium "…"`: Cline sent `reasoning_effort: "medium"` with each request. The gateway's stream held the model's thoughts, which Cline showed, and Cline sent each earlier answer back with `content: null`, its thought as `reasoning_content`, and its call. Each request was answered, and the fix was made, in 18.6 s. The gateway passes a thought sent back over: the model is sent each earlier answer's call, and nothing of its thought.

**With the cloud example,** after the `cline auth` above:

```sh
cline -m gemini-lite "calc.py has a bug: add should add its two numbers. Fix it, then run: python3 -c 'import calc; print(calc.add(2, 3))' and tell me what it printed."
```

**Seen,** on a free account of each provider: with `gemini-lite` twice, in 4.6 s and 5.6 s, the task done. Through the server between it took five requests of 13.6 to 15.9 kB, each answered within 0.9 s. Each of the gateway's answers carried the call's signature, and Cline sent each earlier call back without it: the gateway's client then sends the first call of each earlier answer with the stand-in Google documents in its place ([ADR 0038](../adr/0038-a-thoughts-signature-travels-with-its-call.md)), and the task ran so. In one more run the Gemini API was too busy for the first request, which the gateway answered 503, and Cline sent it again by itself. With `groq-small`, through the server between, right after Continue's run on it: each of the task's four requests was first refused for now, 429 with `Retry-After` of 9, 23, 24 and 24 s, and Cline waited each out and sent the request again. The task was done, in 86.6 s.

**What doesn't work:**

- **A file larger than the shipped model's window.** Asked to read the file of 1,200 lines, Cline's second request, 42.5 kB, was the 400 of a request too long for the model. Cline said "context window exceeded — compacting and retrying", read the file again, met the 400 again, and ended with "error: These messages are too long for the model. Send fewer, or shorter ones. (Request ID: …)".
- **`--thinking` with a model that can't reason:** the gateway refuses `reasoning_effort` for such a model, 400, "This model can't reason before it answers: …".
- **Not looked at:** its interactive interface, `cline -i`, which didn't come up in the terminal the look recorded.

**How this was looked at:** three of its requests, written down by the server between and with Cline's texts taken out, the task's first on the shipped model, its last on `gemini-lite` and a later one with `--thinking medium`, are the tests' fixtures `cline_first.json`, `cline_loop.json` and `cline_loop_thought.json`, in `apps/api/tests/fixtures/gateway/coding_agents/`, which `apps/api/tests/test_gateway_coding_agents.py` holds to what the gateway does with each.

## Codex

Codex 0.144.5 speaks another API of OpenAI's alone, the Responses API. The gateway answers it, at `POST /v1/responses` (see [A question, as OpenAI's Responses API answers one](../getting-started.md#a-question-as-openais-responses-api-answers-one)), but there is no recipe for Codex here yet: as it ships, it offers tools that the gateway refuses, and its own instructions fill the shipped model's window. What was seen, on macOS, on 2026-12-07, with Codex pointed at the gateway by this configuration of a provider:

```toml
model = "standard"
model_provider = "actio"

[model_providers.actio]
name = "Actio"
base_url = "http://localhost:8080/v1"
env_key = "ACTIO_API_KEY"
wire_api = "responses"
```

- **With `wire_api = "chat"`** in its place, Codex ended at once: "Error loading config.toml: `wire_api = "chat"` is no longer supported. How to fix: set `wire_api = "responses"` in your provider config."
- **With the configuration above,** `codex exec` sent `POST /v1/responses`, 47 kB, streamed: instructions of 20,751 characters, an `input` of three messages, and ten tools, eight of them functions named at their top level, one of type `namespace`, a group of tools, and one `web_search`. The gateway offers a model functions alone, and refused the request by name at the first tool that isn't one, 400, `{"error":{"message":"Only functions the program runs itself are offered to a model here, never a tool of OpenAI's own or a group of tools: send each tool of type \"function\", with its `name`.","type":"invalid_request_error","param":"tools[5].type","code":null}}`. Codex printed that whole, and ended, in under a second.
- **With its tools functions alone,** `codex exec --disable multi_agent -c 'web_search="disabled"'`, and the shipped model, whose window is 8,192 tokens, its request, 20,751 characters of them its own instructions, is at the edge of the window. In one run Codex said "Reconnecting... 1/5" to "4/5", twice after a few words of an answer, and after 25 s ended with the gateway's 400, `"This `input` is too long for the model. Send a shorter one."`, `"code":"context_length_exceeded"`; in the next that 400 was its first answer.
- **With a file of five sentences as its instructions beside that,** `--disable goals -c 'model_instructions_file="…"'`, a setting that Codex's own description of it strongly discourages, it fixed a file whose `add` subtracts and ran it, on the shipped model, in two runs of three, 20 and 24 s; in the third the model's `sed` failed and the model said the file was fixed, which it wasn't.

**How this was looked at:** that first request, written down by a server between Codex and the gateway and with Codex's texts taken out, is the tests' fixture `codex_first.json`, in `apps/api/tests/fixtures/gateway/coding_agents/`, which `apps/api/tests/test_gateway_coding_agents.py` holds to that 400. The later ones were run straight at the stack, and are not recorded yet ([ADR 0052](../adr/0052-a-response-is-asked-and-streamed-as-a-chat-completion-is.md), "The looks").
