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
