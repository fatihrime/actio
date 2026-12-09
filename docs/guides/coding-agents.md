# Coding agents

A coding agent is a program that asks a model what to do next, runs the tools the model calls, such as reading a file, editing it or running a command, and sends the results back, until the task is done. The developer gateway, under `/v1`, answers in the form of OpenAI's API and in the form of Anthropic's, which such agents speak. This page has a recipe for each agent that was run on this installation's models through it. [The coding-agent eval](coding-agent-eval.md) runs each of them by its recipe on tasks of its own, and scores each task by the files the agent left.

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

Claude Code, Anthropic's coding agent, speaks Anthropic's Messages API, and can be pointed at another server that speaks it: the gateway answers `POST /v1/messages` and `POST /v1/messages/count_tokens` in that form (see [A question, as Anthropic's API answers one](../getting-started.md#a-question-as-anthropics-api-answers-one)). Anthropic's documentation says that it doesn't support routing Claude Code to models that aren't Claude's, through any gateway: <https://code.claude.com/docs/en/llm-gateway>. What follows is what was seen with Claude Code 2.1.337, on macOS, on 2026-12-06, with the variables below, which a later version may do differently. What was seen later names its version and its day.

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

**In the coding-agent eval,** Claude Code ran the eval's eight tasks on `gemini-lite` by this recipe twice, a minute between two tasks, and all eight passed each time: 2.1.339 on 2026-12-08, in 16.4 to 86.0 s and 6 to 18 requests a task, and 2.1.340 on 2026-12-09, in 17.0 to 79.0 s and 7 to 18 requests a task. The eval's table has the second run: in the first, requests that weren't its own, asked with the run's key meanwhile, were counted into one of its tasks. What its requests met on a free account, 95 of them in the first run and 90 in the second:

- **The provider's limit of a minute, three times on 2026-12-08.** The Gemini API refused three requests itself, and said to wait 22, 20 and 24 s. By the gateway's log, 8, 10 and 13 requests had been asked of the model in that minute by the clock, fewer than its 15, and 14, 17 and 13 in the sixty seconds before, each of some 80 kB: so most likely the minute's 250,000 tokens. The refusal's own words were not kept. The gateway answered each such request 503, and the one after it 429, with the wait as `Retry-After`. Claude Code waited and asked again, and the task went on.
- **Three refusals by the provider again on 2026-12-09, with its count of the tokens.** It refused three requests itself, in two of the eight tasks, each within 0.4 s: the 11th and the 13th asked in one minute by the clock, and the 13th in another. By the provider's own count, the requests it had answered in that minute had read 194,099, 214,164 and 238,292 tokens by then, some three quarters of them from its cache, and each of Claude Code's 83 counted requests read 18,643 to 22,217: under the minute's 15 requests, and near its 250,000 tokens, if the provider counts those it reads from its cache, which was not measured. The first refusal named no wait that the gateway noted, and the request after it, 0.9 s later, was answered. The other two said to wait 9 s and 17 s, to the next minute by the clock, and the gateway answered the request after each 429, with that wait. Claude Code printed nothing at any of them, waited and asked again, and both tasks passed.
- **A server too busy to begin, in a single task just before the first run:** two of nine requests got no first word within the 30 seconds the example gives the Gemini API, and were answered 503, "The model's server can't be reached, or is too busy. Try again in a moment." Claude Code asked each again at once and was answered, and the task, done in some 10 s when the provider answers at once, took 162.5 s.
- **An answer that broke off, in the second run:** the first answer of one task broke off 2.8 s after it was asked. Claude Code asked again at once, which was answered 503 after 1.5 s, the model's server away or too busy, and again, which was answered. It printed nothing of either, and the task passed, in 24.0 s.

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
- **`--yes-always`** has Aider answer its own questions with yes: it added `.aider*` to `.gitignore`, and opened the address of its release notes. The look had a stand-in in the browser's place, which printed each address Aider opened. Read in Aider 0.86.2's source, and not seen in a run: one new installation in ten, chosen at random, is asked whether anonymous analytics may be collected, `--yes-always` answers that question yes too, and `--no-analytics` keeps Aider from asking it.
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

Codex, OpenAI's coding agent, speaks another API of OpenAI's alone, the Responses API: it asks the gateway `POST /v1/responses` (see [A question, as OpenAI's Responses API answers one](../getting-started.md#a-question-as-openais-responses-api-answers-one)), streamed, with the model's tools as functions once the profile below has taken away the two that aren't. What follows is what was seen with Codex 0.144.5 (`codex-cli 0.144.5`), on macOS, on 2026-12-07, with the files below, which a later version may do differently: the figures are 0.144.5's but where a sentence names another version, and what was seen of 0.174.0, the newest version on that day, names it and its day, most of it under "With a newer Codex", below.

**What to set:** a profile, the file `~/.codex/actio.config.toml`, which `codex --profile actio` lays over Codex's own configuration. Codex's help says of `--profile`: "Layer $CODEX_HOME/<name>.config.toml on top of the base user config". So the recipe changes nothing of Codex's own configuration, `config.toml`, which stays set up as it was, and nothing of a login Codex has.

```toml
model = "standard"
model_provider = "actio"
web_search = "disabled"
model_instructions_file = "actio-instructions.md"
model_context_window = 8192

[model_providers.actio]
name = "Actio"
base_url = "http://localhost:8080/v1"
env_key = "ACTIO_API_KEY"
wire_api = "responses"

[features]
multi_agent = false
goals = false
```

What each line is for:

- **`model`** is the model's name, as `GET /v1/models` lists it, and **`model_provider`** names the table `[model_providers.actio]`, which says where Codex sends its requests: `base_url`, to which it adds `/responses`, with the key from the environment variable that `env_key` names, in the API `wire_api` names. At its start Codex printed `model: standard` and `provider: actio`. Without the variable it printed "ERROR: Missing environment variable: `ACTIO_API_KEY`." and asked nothing. With `wire_api = "chat"` in the place of `"responses"`, Codex ended at once: "Error loading config.toml: `wire_api = "chat"` is no longer supported. How to fix: set `wire_api = "responses"` in your provider config."
- **`web_search = "disabled"` and `multi_agent = false`** take away the two tools that aren't functions. As it ships, Codex offers ten tools, one of type `namespace`, a group of tools, and one `web_search`. The gateway offers a model functions alone, and refuses the request by name at the first tool that isn't one, 400, `` {"error":{"message":"Only functions the program runs itself are offered to a model here, never a tool of OpenAI's own or a group of tools: send each tool of type \"function\", with its `name`.","type":"invalid_request_error","param":"tools[5].type","code":null}} ``. Codex printed that whole, and ended, in under a second.
- **`goals = false`** takes away three functions, `get_goal`, `create_goal` and `update_goal`, so that Codex 0.144.5 offers the model five, each a function, and 0.174.0 four. With them offered, a model that calls `create_goal` ends a session of 0.174.0's at the gateway: see "Codex's goals", under "What doesn't work", below.
- **`model_instructions_file` and `model_context_window`** are for the shipped model's window of 8,192 tokens, and the cloud example's profile leaves them out (below). `model_context_window = 8192` tells Codex the window: its first request was then 10.3 kB, 2,650 tokens read by the model's server, the second part of Codex's own `developer` message 1,121 characters, where without the line it was 12.3 kB and 3,132 tokens, that part 3,173 characters; and told the window, Codex asks for a summary of its conversation before the window is full, and goes on (see "Seen", below).
- **`model_instructions_file`** names a file whose text Codex sends as its instructions, in the place of its own: a name with no folder is read from beside the profile. Codex's own description of the setting, in the schema of its configuration, says: "Optional path to a file containing model instructions that will override the built-in instructions for the selected model. Users are STRONGLY DISCOURAGED from using this field, as deviating from the instructions sanctioned by Codex will likely degrade model performance." The recipe uses it all the same for the shipped model, because Codex's own instructions, 20,751 characters, don't fit its window beside Codex's tools (see "What doesn't work", below). For a model with room, the cloud example's profile leaves Codex its own.

The instructions for the shipped model, `~/.codex/actio-instructions.md`, beside the profile, six sentences written for this recipe:

```text
You are a coding agent in a terminal. Use exec_command to run shell commands in the working folder. Read a file before you change it. Change a file with a short python3 command that rewrites it, never with sed -i, which differs between systems. After a change, run what the task asks and check what it prints. When the task is done, say what you did in one sentence.
```

The sentence on `sed -i` is there because, without it, the model's first edit in each of three runs was a `sed -i` written as another system's `sed` takes it, which failed on macOS.

Then, with the key in the variable the profile names, `codex --profile actio` starts a session to type into, in a folder that is a git repository:

```sh
export ACTIO_API_KEY=act_…
codex --profile actio
```

A name the gateway doesn't offer, given as `-m nosuchmodel`: Codex printed "ERROR: Reconnecting... 1/5" to "5/5", then "ERROR: unexpected status 404 Not Found: No model is called that. GET /v1/models lists them., url: http://localhost:8080/v1/responses, request id: …", after 6.5 s.

**With the shipped local model,** the task of the look, in print mode, in a git repository whose `calc.py` has an `add` that subtracts:

```sh
codex exec --profile actio --sandbox workspace-write "calc.py has a bug: add should add its two numbers. Fix it, then run: python3 -c 'import calc; print(calc.add(2, 3))' and tell me what it printed."
```

At its start `codex exec` printed `approval: never` and `sandbox: workspace-write [workdir, /tmp, $TMPDIR]`. Without `--sandbox workspace-write` it says `sandbox: read-only`, and what a write of the model's meets there was not looked at. Outside a git repository it printed "Not inside a trusted directory and --skip-git-repo-check was not specified." and asked nothing; with `--skip-git-repo-check` it ran there. At each start it printed "warning: Model metadata for `standard` not found. Defaulting to fallback metadata; this can degrade performance and cause issues.", and with `model_context_window` also "warning: Skill descriptions were shortened to fit the 2% skills context budget. Codex can still see every skill, but some descriptions are shorter. Disable unused skills or plugins to leave more room for the rest."

At a start with a new home folder Codex also asks GitHub for its plugins, which is none of the gateway's: `git ls-remote https://github.com/openai/plugins.git HEAD`, and a shallow fetch of that repository into `~/.codex/.tmp/plugins`. Seen on 2026-12-08, of 0.174.0 for 8 s beside its task, and of 0.144.5 by the folder it left. One more line under the profile's `[features]`, `plugins = false`, turns Codex's plugins off for the profile, and then neither version asked; each version's first request to the gateway had the same tools and the same messages with the line and without. The recipe leaves the line out, and the eval adds it.

**Seen,** on an M1 Pro with 16 GB, the model on Ollama 0.40, the machine busy with other work throughout:

- **In print mode, twelve runs:** ten as written, straight at the stack, the last of them with the lines cut out of this page, and two through a server that wrote its requests down. Three of the ten, timed one after another, the task's line alone, at a load of 10 to 13: 17.3 s, 13.8 s and 18.7 s, in two to four commands, 3,019 to 3,439 tokens by Codex's own count ("tokens used"). In nine of the twelve the file was fixed, the command run, and "5" told. Six other runs as written came after a quarter of an hour of answers back to back, or right after the stack's images were built, and took 32.5 to 52.0 s; in one recorded then the model wrote 12 to 15 tokens a second, where in one recorded just before the three timed ones it wrote 37. The run of this page's own lines took 24.8 s.
- **In three of the twelve the model said it had fixed the file, and hadn't:** in the second of those three timed runs and in one through the server between, the model read the file, ran the command, which printed "-1", and answered that it had fixed the file and that the command now printed 5. In the run of this page's own lines it tried `sed -i` all the same, which failed, ran the command four times, which printed "-1" each time, and answered the same. Each time the file was as it had been. So look at the change, as `git diff` shows it, before you take the answer's word for it. The coding-agent eval's two runs of its eight tasks, with 0.174.0, saw none of it: twelve of the sixteen tasks ended by themselves with status 0, and the files of all twelve passed (below).
- **Request by request,** through the server between, the run that fixed the file took four requests of 10.3 to 11.5 kB, each answered, in 28.0 s: the model called `exec_command` three times, `cat calc.py`, a here-document that writes the file, and the check, and then answered in words. The model's server counted 2,650 tokens read at the first request, and 2,744, 2,876 and 2,974 at the next, all but about a hundred of each from its cache. Codex sent each earlier call back as an item of type `function_call`, with `name`, `arguments` and `call_id`, each result as `function_call_output` with its `call_id` and text, and an answer's words as a `message` of the role `assistant`.
- **Typed,** `codex --profile actio` in a git repository: Codex first asked "Do you trust the contents of this directory? Working with untrusted contents comes with higher risk of prompt injection. Trusting the directory allows project-local config, hooks, and exec policies to load.", with "1. Yes, continue" and "2. No, quit". After Enter its screen said `model: standard`, and that day a box "Update available! 0.144.5 -> 0.174.0". The fix typed in ("calc.py has a bug: add should add its two numbers. Fix it.") was made and run without a question, in five requests of 14.8 to 16.4 kB, the first 3,566 tokens read. No sign-in was asked for.
- **A task that outgrows the window,** through the server between: ten files of 2.2 kB each, read one a command, then the ten functions' names asked for. After its seventh answer, 7,392 tokens read, Codex asked for a summary of its conversation, one more request, 23.7 kB, which offers the model no tool. The first such request failed in its stream: the model called a tool all the same, which the gateway ends as `response.failed`, `server_error`, "The model's server failed. What the model wrote was counted against this key's account.", after 25.2 s; Codex printed "ERROR: Reconnecting... 1/5" and sent it again, which was answered with a summary of 294 tokens. Codex printed "context compacted" and "warning: Heads up: Long threads and multiple compactions can cause the model to be less accurate. Start a new thread when possible to keep threads small and targeted.", and went on with a conversation of four messages, 11.8 kB, 3,016 tokens read: it read the four files left and named the ten functions, all right, in fourteen requests, 88.4 s. Without `model_context_window`, its eighth request, 30.5 kB, was the 400 of an `input` too long for the model, which Codex printed twice, and the task was over, after 31.4 s.
- **A file larger than the window,** `big.py`, 1,200 lines, 19.4 kB, and "Read big.py with cat and tell me what function_7 returns.": Codex cut the command's output itself before it sent it, to 10,209 characters, beginning "Warning: truncated output (original token count: 4845)" and "Total output lines: 1200", the file's beginning and end kept. The second request was 21.2 kB, 6,246 tokens read, and the model answered right, "`function_7(value)` returns `value + 7`.", in 17.7 s; without the window's line it was 23.4 kB, 6,808 tokens read, and the answer right too, in 23.1 s. Continue and Cline met the 400 at such a file.
- **With reasoning,** two more lines of the profile, above `[model_providers.actio]`:

    ```toml
    model_reasoning_effort = "medium"
    model_supports_reasoning_summaries = true
    ```

    Each request then had `reasoning` `{"effort": "medium", "summary": "auto"}` and `include` `["reasoning.encrypted_content"]`, where without the two lines it has `reasoning` `null`, and with `model_reasoning_effort` alone `null` too. The gateway's stream held the model's thoughts, each an item of type `reasoning` before its call, and Codex sent each back as an item of type `reasoning`, its text as `content` and `encrypted_content` `null`: the gateway passes a thought sent back over. Two runs through the server between, both fixing the file: eight requests in 31.7 s, and four in 59.6 s, the machine at a load of 30. Reasoning is not part of the recipe: Codex asks a model it doesn't know for none, and the two lines are a choice.

- **With a newer Codex:** 0.174.0, the newest on that day, installed with `npm install @openai/codex` into a folder of its own, was run once with the same profile and the same command, on the shipped model, through the server between. The task was done, in six requests of 13.4 to 15.8 kB, each answered, in 18.0 s, the model's server counting 3,089 tokens read at the first: the model wrote the file again by a here-document, with a line of its own before the function, and the check printed 5. Its requests have another form, which the gateway takes as it stands: no member `instructions`, the recipe's file the first message of `input`, of the role `developer`, and Codex's own `developer` message after it; four tools, each a function, `exec_command`, `write_stdin`, `request_user_input` and `view_image`; `reasoning` `{"summary": "auto"}` with no `effort`, which asks for no reasoning; `parallel_tool_calls` `true`; each message with an `id`; and each earlier call sent back with the `id` and the `status` the gateway's answer gave it, which the gateway passes over. It printed two warnings more: before its header, "WARNING: This thread is configured to ask a human for approval. `codex exec` runs non-interactively and immediately rejects approval requests it receives.", its header then saying `approval: on-request` where 0.144.5 said `never`; and twice a warning that began "warning: `[features].multi_agent` is deprecated. It still controls the V1 fallback."
- **In the coding-agent eval,** 0.174.0 ran the eval's eight tasks on the shipped model twice, by this recipe: on 2026-12-07 five passed and three were still being worked on at the eval's 300 s, and on 2026-12-08 seven passed, in 21.7 to 158.0 s and 5 to 19 requests a task. The eighth, a function to write from its docstring, ended after 249.4 s with "ERROR: Incomplete response returned, reason: max_output_tokens", the model at its longest answer, and status 1. In two of that day's tasks Codex asked for a summary of its conversation and went on ("context compacted").

**With the cloud example,** `config/examples/free-cloud` (see [Models](../getting-started.md#models) for how to use it): the same profile with `gemini-lite` in the place of `standard`, and without the two lines `model_instructions_file` and `model_context_window`, which are the shipped model's, so that Codex keeps its own instructions; and the same command. The profile whole:

```toml
model = "gemini-lite"
model_provider = "actio"
web_search = "disabled"

[model_providers.actio]
name = "Actio"
base_url = "http://localhost:8080/v1"
env_key = "ACTIO_API_KEY"
wire_api = "responses"

[features]
multi_agent = false
goals = false
```

**Seen,** on 2026-12-07, on a free account of each provider, with the profile as it was until 2026-12-08, without `goals = false`, so that Codex 0.144.5 offered eight functions:

- **As written,** three runs, each begun in a minute of its own: 20.6 s, 11.7 s and 12.0 s, the file fixed and "5" told each time, 31,222, 25,350 and 23,644 tokens by Codex's own count. In the first, a stream broke off, and Codex printed "ERROR: Reconnecting... 1/5" once and sent the request again. In that run the model also called `apply_patch`, which is none of the eight functions: Codex printed "ERROR codex_core::tools::router: error=unsupported call: apply_patch", and the model then wrote the file with a here-document.
- **Request by request,** through the server between: nine requests of 36.1 to 39.6 kB, the task done in 25.4 s, each answer within 3.3 s, the model calling `exec_command` and `update_plan` in turn. The Gemini API counted 8,083 tokens read at the first, and 8,232 to 8,822 at the next, some 6,080 of each from its cache. One stream ended early, its last event `response.failed`, `server_error`, "The answer broke off: nothing more of it came from the model's server. Try again in a moment.", and Codex sent the same request again, which was answered.
- **The signature:** each of the gateway's answers carried the thought's signature beside its call, as `extra_content`, and Codex sent each call back with `name`, `arguments` and `call_id` alone. The gateway's client then sends the first call of each earlier answer with the stand-in Google documents in its place ([ADR 0038](../adr/0038-a-thoughts-signature-travels-with-its-call.md)), and the task ran so.
- **With reasoning,** the two lines above added, through the server between: three requests, the task done in 6.9 s. No answer held an item of type `reasoning`, and the answers' `output_tokens` were 211, 212 and 174.

**Seen of 0.174.0,** on 2026-12-08 and 2026-12-09, on `gemini-lite`:

- **In the coding-agent eval,** on 2026-12-08, 0.174.0 ran the eval's eight tasks, a minute between two tasks, with the profile still without `goals = false`: all eight passed, in 22.4 to 104.9 s and 7 to 17 requests a task. Eight of its streams broke off within 4.4 s, and Codex printed "ERROR: Reconnecting... 1/5" at each and asked again; four requests were answered 503, the provider too busy, and it asked each again without a word. One task ended with status 1, its file fixed: see "Codex's goals", below.
- **In the eval again, with the profile as above,** on 2026-12-09, which is the run the eval's table has: all eight passed, in 9.6 to 30.0 s and 6 to 16 requests a task, each ending with status 0. Each of its 81 requests was answered: no stream broke off, and none was refused. In one task the model called `apply_patch`, as in a run of 2026-12-07, above: Codex printed "ERROR codex_core::tools::router: error=unsupported call: apply_patch", and the model then wrote the file by a Python script.
- **At a refusal for now,** on 2026-12-08, 0.174.0 waited as `Retry-After` said, and asked again: 2.0 s and 3.0 s later at the model's requests of a minute, each with "ERROR: Reconnecting... 1/5", and once 154.0 s later, when the gateway's count of the model's requests of a day was spent.

**What doesn't work:**

- **A model whose provider's budget of a minute is small.** Codex 0.144.5 ends its task at an HTTP 429, whatever `Retry-After` says ("exceeded retry limit, last status: 429 Too Many Requests"), where Aider, Continue and Cline wait it out and send the request again. Codex 0.174.0, where it was seen, waited as `Retry-After` said (above). The example's `groq-small` has 8,000 tokens a minute, and one of Codex's requests with its own instructions, 36.1 kB, was 7,159 tokens by Groq's count. Run on it, `-m groq-small` added to the command, through the server between: the first request was answered; the second met Groq's own refusal, with a wait of 50 s by the gateway's log, which the gateway answered 503, "The model's server can't be reached, or is too busy. Try again in a moment."; Codex asked again at once, and the gateway refused that request for now itself, 429 with `Retry-After: 50`, and sent Groq nothing: a request no model has room for isn't sent to a provider that said to wait ([ADR 0030](../adr/0030-the-providers-budgets-are-counted.md), revision of 2026-12-07). Codex ended after 1.8 s with "ERROR: exceeded retry limit, last status: 429 Too Many Requests, request id: …", the file as it was. Two of its three requests reached Groq. `groq-large` has the same 8,000 tokens a minute in the example; Codex was not run on it.
- **Codex's goals, with 0.174.0.** Without `goals = false`, Codex offers the model `get_goal`, `create_goal` and `update_goal`. When the model calls `create_goal`, Codex 0.174.0 sends back, after the call and its result, one more item of type `function_call_output`, with a `name`, `goal_objective`, a `namespace`, `agent`, and no `call_id`, a form of a result that OpenAI's own SDK types. The gateway takes a function's result by the `call_id` of its call alone, and refuses the request, 400, "A function's result is the result of a call that an earlier item of `input` made: its `call_id` is the `call_id` of no call before it.", naming the item as its `param`. The item stays in the conversation, so every later request of the session is refused the same.
    - **Seen once in fifteen tasks** on `gemini-lite`, on 2026-12-08, with the cloud profile as it was until that day, without the line: after the model's last words, the file fixed by then, Codex printed that error twice, its `param` `input[30].call_id`, and ended with status 1. That request was not written down.
    - **Made again against a stand-in server** that answered with a call of `create_goal`: 0.174.0 sent the item in its next request and in each after it, and 0.144.5 sent none. A call of `get_goal` or `update_goal` added no such item. With `goals = false`, neither version offers the three functions, and a call of one all the same is Codex's own "unsupported call", sent back as any call and its result.
    - **With the line,** in the eval's eight tasks on `gemini-lite` on 2026-12-09: 81 requests, and the gateway refused none.
- **Codex's own instructions on the shipped model.** Without `model_instructions_file` and `goals = false`, eight functions, Codex's first request was 36.1 kB, its instructions 20,751 characters, and the gateway's first answer was the 400, twice of twice, in 0.8 s and 0.3 s: Codex printed twice `` ERROR: {"error":{"message":"This `input` is too long for the model. Send a shorter one.","type":"invalid_request_error","param":"input","code":"context_length_exceeded"}} ``.
- **Reasoning with a model that can't reason:** the gateway refuses, for such a model, a request whose `reasoning` has an `effort` other than `none`, 400, "This model can't reason before it answers: …".
- **Not looked at:** a typed session on the cloud example; Codex on Linux or Windows; its desktop app and its extension for an editor; an image; `codex review`; and of 0.174.0, its typed sessions.

**How this was looked at:** every run was in an environment of its own whose home folder was a scratch one, so that `~/.codex` held the recipe's files and nothing else, and no login. In the runs through the server between, that server's address was the profile's `base_url`, and it wrote down each request and its answer. Seven of those requests, with Codex's texts taken out, are the tests' fixtures: the task's first and last on the shipped model, `codex_recipe_first.json` and `codex_loop.json`; a later one with reasoning, `codex_loop_thought.json`; a later one on `gemini-lite`, `codex_loop_unsigned.json`; the request for a summary, `codex_summary.json`; and 0.174.0's first and last, `codex174_first.json` and `codex174_loop.json`. Beside them, `codex_first.json` is Codex's first request as it ships, refused by name. They are in `apps/api/tests/fixtures/gateway/coding_agents/`, which `apps/api/tests/test_gateway_coding_agents.py` holds to what the gateway does with each: a change to the gateway that would refuse what Codex sends with this recipe fails a test.
