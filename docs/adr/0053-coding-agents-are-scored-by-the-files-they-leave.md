# 0053. The coding agents are run on tasks of the repository's own, and scored by the files they leave

- **Status:** accepted
- **Date:** 2026-12-07

## Context

[Coding agents](../guides/coding-agents.md) has a recipe for each of five agents, Claude Code, Aider, Continue's `cn`, Cline and Codex, each written from a few looks: one small task, run by hand, a few times. Nothing said how often an agent does a task through the gateway, on which model, by which recipe, at what cost, nor kept the answer so that a later version, model or change to the gateway could be held against it.

What the choice had to fit, read on 2026-12-07:

- **An agent's word is no result.** In the recipes page's looks, Codex answered that it had fixed the file, and hadn't, three times in twelve; and an agent's exit status is 0 whether its task was done or not.
- **What the gateway counts for a key:** `GET /api/key` (`KeySpent` in `actio.api.keys`) says `spent`, `credits` and `requests`, sums that only grow, and isn't itself counted against the key's pace. It says no tokens, and a request that was refused, or whose model failed, is in neither sum. A key's row is written when an answer is counted, a moment after the answer ends.
- **What the gateway lists:** `GET /v1/models` names the models, and says nothing of their windows; the models file says each one's `context_window`, and `actio.catalog.read_file` reads it, as `scripts/preflight.py` does.
- **The agents' own counts of tokens:** two of the five print one, Aider and Codex, each in its own words.
- **The shipped model's window,** 8,192 tokens: a task has to fit it beside each agent's own instructions. Claude Code's whole first request was some 18,500 tokens on the recipes page, so a window under 32,768 would leave less than half for the task, and it runs there with `--bare`; Codex runs there with the page's first profile.
- **Where the agents keep their state:** each in the home folder, or where a variable names (`CLAUDE_CONFIG_DIR`, `CODEX_HOME`): their login, configuration and history. Aider 0.86.2's source asks one new installation in ten whether anonymous analytics may be collected (`aider/analytics.py`, `PERCENT = 10`), and `--yes-always` answers that yes (`aider/io.py`, `confirm_ask`); `--no-analytics` keeps it from asking. Its source also has a command its model suggests run only at an explicit yes, which `--yes-always` doesn't give.
- **What a run touches:** run with `HOME` a scratch folder and `CODEX_HOME` its `.codex`, Codex wrote nothing under the machine's own `~/.codex`, and Claude Code ran with `CLAUDE_CONFIG_DIR` the scratch home's `.claude`. Asked its version with the machine's own home, `cn --version` made `~/.continue/logs/cn.log` there.
- **What the agents run:** the recipes run them without a question, so a model's commands run on the machine: Cline in its yolo mode, Continue's `Bash` in print mode, Codex in its `workspace-write` sandbox, Claude Code `python3` alone, Aider none.
- **The repository's rules:** written from scratch, fictional data only, no secret in a file, and `.gitignore` ignores `out/`, `build/` and `dist/` anywhere.
- **One person maintains it,** on a laptop, with no budget: no new dependency, no service, and nothing that needs a container per agent.

## Options considered

**How a task's result is read:**

1. **From the agent:** its answer, or its exit status.
    - Con: wrong three times in twelve for one agent in the recipes' looks, and the status is 0 either way.
2. **From the files it left, by tests it never sees.** Chosen.
    - Pro: what the agent did is what counts, whatever it said.

**Which tasks:**

1. **A public benchmark's.**
    - Con: a model may have seen them in its training, and they aren't the repository's to ship.
2. **Tasks of the repository's own,** eight small ones, written from scratch, about a fictional bicycle shop. Chosen.
    - Con: eight is coarse: one task is 12.5 points of a pass rate.

**What a task cost:**

1. **A server between the agent and the gateway,** which counts each request's tokens.
    - Con: something of the eval's own in every request, between the agent and what it is measured on.
2. **The agent's own count of tokens.**
    - Con: only two of the five print one.
3. **The gateway's own count:** `GET /api/key`'s `spent`, before the agent starts and after it ended. Chosen.
    - Con: no tokens; and a count that comes a moment late, which the reading waits for.

**Where an agent runs:**

1. **A container for each task.**
    - Pro: what a model's command does stays in it.
    - Con: an image for each agent, its login and version kept in step, and the gateway reached from inside: more than a first version.
2. **A temporary folder on the machine,** with a home of its own and a clean environment. Chosen.
    - Con: a model's commands run on the machine, with the permissions each recipe gives its agent.

**How many attempts:**

1. **Several for each task,** and a rate of them.
    - Con: the time and the credits of a run several times over, and a free provider's limits of a day.
2. **One** (pass@1). Chosen.

**Where it lives:**

1. **A package of the workspace.**
    - Con: a member to keep for a script that serves no process.
2. **A folder at the root, `evals/agents/`,** run as a module, `uv run python -m evals.agents`. Chosen.

## Decision

**`make eval-agents` runs each agent of the recipes page that is on PATH, by its recipe, through the gateway of the running stack, on eight tasks of the repository's own, one attempt each; a task passed when its hidden tests pass on the files the agent left, and what it cost is what the gateway says the key spent.**

1. **Where:** `evals/agents/`, run from the root as `uv run python -m evals.agents` (`make eval-agents`), with the standard library, `httpx2` and `actio.catalog.read_file` alone, the models file found as `make preflight` finds it, by its own functions. Not a workspace member; no new dependency.
2. **A task** is a folder of `evals/agents/tasks/`: `task.toml` with `about`, `prompt` and `files`, the files Aider is handed; `repo/`, a few small files of standard-library Python; `hidden/test_hidden_*.py`, `unittest` tests; and `solution/`, the files a right answer changes. The prompt, or the files' docstrings, state everything the hidden tests check.
3. **The result is read from the files:** once the agent has ended, or was ended at the limit, the hidden tests are copied into the work folder and run there, on the eval's own interpreter, isolated. The task passed when every one of them ran and passed, and one at least ran. The hidden tests are nowhere under the task's temporary folder while the agent runs, and no path inside the repository is in anything the agent is handed: its `PATH` is the runner's without the entries that lie inside the repository, and the wrappers of 10 name the interpreter itself, outside the virtual environment. The hidden tests take the place of whatever the agent left at their names, and their run reads no compiled file the agent's run left.
4. **One attempt** a task, with a time limit, 300 s unless given. A task not ended in time is ended, recorded as `timeout`, and scored by its files like any other.
5. **The cost is the gateway's count:** `spent.credits` and `spent.requests` before the agent starts, and after it ended, read again until two reads a second apart agree, ten seconds at the most. The first question, and what a recipe runs before the task, are in no task's figures. No tokens.
6. **The key** is `ACTIO_API_KEY`; without it, one line, status 1, nothing asked. It is never printed nor written, and a kept output and work folder have `act_…` in its place.
7. **The recipe** is the page's for the model's window: under 32,768 tokens the small-window recipes, any other the whole ones; `--recipe` overrides. A test holds each recipe to the page's code blocks.
8. **Each agent runs as its recipe writes it,** in print mode, plus only what a run nobody watches needs: a home of its own for each task, a clean environment (`HOME`, `PATH`, `TERM`, `BROWSER=echo`, and its own variables), stdin closed, a fresh git repository with its author in its own config; for Claude Code `CLAUDE_CONFIG_DIR`, for Codex `CODEX_HOME`, for Aider `--no-analytics`, `--no-check-update` and `--no-show-release-notes`, for Cline its `cline auth` into the task's home, neither timed nor counted, whose failure stops the run in one line. Each agent's version is asked once, in the same clean environment and a home of its own.
9. **No process of an agent outlives its task, nor the run:** it runs in a process group of its own, whose every process is ended at its end and at the limit, SIGTERM and then SIGKILL. SIGINT, SIGTERM and SIGHUP end a run alike, but one that was ignored when the run began, as under `nohup`: the group is ended, which nothing that arrives meanwhile cuts short, the task's temporary folder is removed, no more results are written, and the status is 128 and the signal's number. An agent in a group of its own gets no hangup from a terminal that closes, so the runner has to end it. No signal is blocked for it: a signal's mask would be inherited by every process the eval starts, and an agent would never hear its SIGTERM. The runner's handler keeps a signal that comes during an ending until the ending is over instead.
10. **`python3` and `python`** are the eval's own interpreter, by two wrappers first on the agent's PATH, which name the interpreter itself, and the hidden tests run on it too. macOS and Linux; not Windows.
11. **Before the first task,** the gateway's list of models, and one short question to the model, untimed and uncounted: a refused key, a model not offered and a model that doesn't answer each end the run in one line, with no agent started.
12. **The results** are a JSON file a model, `evals/agents/results/<model>.json`, written only by a run of every task; a run replaces the blocks of the agents it ran and keeps the others. No path, no user or host name, no key: of the machine, `platform.system()` and `platform.machine()` alone.
13. **The table,** `evals/agents/RESULTS.md`, is written from every results file, and a test holds it to them. The eval's page on the site includes it.
14. **The tasks' files are data:** ruff formats them and judges nothing of them, mypy leaves them out, and pytest never collects them. The runner and its tests are held as `scripts/` is.
15. **Not in CI:** it needs the agents, a stack and a model. `make check` runs its tests, against stand-in agents and a stand-in gateway, and each task's soundness: its hidden tests fail as given and pass with its solution.

## Consequences

- **Easier:**
    - whether an agent does a task through Actio, on a model, and what it cost, is a run of one command, kept as a file and a table;
    - a change to the gateway, a new version of an agent or another model can be held against a run before it;
    - a change to the recipes page that the eval doesn't follow fails a test.
- **Harder:**
    - **a recipe is written twice,** on the page and in `evals/agents/recipes.py`, which a test holds alike;
    - **a new task** is four parts, held sound by a test, and a row of the README's list.
- **What it leaves:**
    - **no tokens:** the gateway says none for a key;
    - **one attempt, of eight tasks:** a pass rate is coarse, one task 12.5 points, and says nothing of how often an agent does a task;
    - **model-written commands run on the machine,** in a temporary folder, with the permissions each recipe gives: no container;
    - **a process that leaves the agent's process group itself** is out of the eval's reach;
    - **the hidden tests are files on the same disk:** nothing an agent is handed names the repository, but an agent runs as the person does, and only Codex's recipe has a sandbox, so one that searched the machine could read them. Nothing guards against a model that sets out to cheat;
    - **a request the gateway refused, or whose model failed, is in no figure:** an agent may have asked more often than its requests say;
    - **the agents' versions move:** a result is the version's it names;
    - **Windows** isn't supported.
- **How to reverse it:** take out `evals/`, the target `eval-agents` in the `Makefile` with its name in `.PHONY`, `evals/agents/tests` from pytest's `testpaths` and its row in the tests' table of `docs/development.md`, `evals` and its `exclude` from mypy's settings and ruff's `exclude`, the page `docs/guides/coding-agent-eval.md` with its entry in `zensical.toml`, the section "The coding-agent eval" in `docs/development.md`, and the rows that name the eval in `AGENTS.md`, `docs/index.md` and `docs/guides/coding-agents.md`.

## Measured

On 2026-12-07, on an M1 Pro with 16 GB, the stack as `make up` runs it, the shipped model, Qwen 3.5 4B, on Ollama 0.40.16; Claude Code 2.1.337, Aider 0.86.2, Continue's `cn` 1.5.47, Cline 3.0.76 and Codex 0.144.5. Every run is one attempt, so each figure is what one run did.

- **Before the build, by a throwaway** that started each agent as the runner does, on three of the tasks, fifteen runs. Every agent ran without a terminal, and none asked a question.
    - `cart-total` passed with all five, in 15.0 to 33.4 s.
    - `parse-duration` passed with none. Aider and Continue ended with status 0 after 30.5 s and 38.2 s, the function wrong. Claude Code and Codex were still working at 300 s, after 15 and 11 counted requests. Cline ended itself after 103.1 s, with one request counted.
    - `split-row` passed with three, Aider, Continue and Cline.
- **The runner, on all eight tasks:**
    - Aider passed six, in 11.9 to 28.5 s a task, two requests each, 7,574 credits in all. Run again half an hour later, it passed seven, 7,540 credits in all: `split-row` failed in the first run and passed in the second, and in the throwaway's.
    - Continue passed four, in 11.4 to 108.4 s a task, 3 to 16 requests, 18,370 credits in all.
- **The runner, on some tasks,** the other three agents:
    - on `cart-total` and `slug`: Claude Code passed one of the two, Cline both, `slug` in 126.3 s and 17 requests, and Codex both;
    - all five on `cart-total` and `discount-boundary`: ten of ten, in 11.3 to 38.8 s;
    - Claude Code, Cline and Codex on `parse-duration` with a limit of 25 s: each ended at 25.0 s and recorded as `timeout`, with no process of theirs left afterwards and no temporary folder.
- **An agent's word:** every failure looked at in its kept folder was the model's own, a field's quotes kept, a run of separators not made one. Claude Code's answer for `slug` listed the docstring's five examples as what its function gives, and the function failed two of them.
- **What the first runs found in the gateway:** the model's client ends an answer whose stream says nothing for 20 s ([ADR 0036](0036-a-chat-completion-is-streamed-from-its-first-piece.md), Context), and Ollama's stream says nothing while the model writes a call of a tool, which it hands over whole. So a call the shipped model takes more than 20 s to write, some 750 tokens at the 37 tokens a second it wrote that day, is cut off: "The answer broke off: nothing more of it came from the model's server. Try again in a moment.", counted for nothing, and the same again at the next try.
    - **Counted:** in the throwaway's half hour, 12 of the 170 requests the gateway took ended so: two in Claude Code's run of `parse-duration`, four in a row in Cline's, which then gave up, five in Codex's, and one in a second run of Cline's.
    - **Measured apart:** one recorded request of Cline's, sent five times to Ollama's own API and five times through the gateway, in turns. At Ollama the stream was silent for 10.0 to 26.0 s before the call came, 483 to 1,098 tokens written. Through the gateway two of the five ended with the error exactly 20.0 s after the answer's last words, one was answered after 19.3 s of silence, and two were calls with no words before them.
    - So an agent that writes a file through a tool on the shipped model meets it at an edit of some fifty lines, whatever the agent. Aider, which has the model write the file in its answer, doesn't.
- **So no results are committed with this record:** a table measured that day would say more of this fault than of the agents. The first results are written once it is fixed, by a run of every agent on every task.
- **The person's own folders:** asked its version by hand with the machine's own home, before the build, `cn --version` made `~/.continue/logs/cn.log` there, which is why the runner asks a version in a home of its own. After the runner's real runs, nothing under the machine's own `~/.codex`, `~/.continue` or `~/.cline` was newer than their start.
- **The eval's own tests:** 93, which need no agent, stack or model. Forty-two mistakes were planted in a copy of the tree, one at a time, in the runner, the recipes, the results and the tasks, and 41 failed a test. The one that failed nothing took the hiding of the key out of an agent's version, where no key can be, since the version is asked without the agent's own variables: the hiding came out. One planted earlier, on the first build, had failed nothing either, a task passing whose hidden tests ran none, which code that never ends reaches: it has its test since.
- **The window:** an agent that goes on asking outgrows the shipped model's 8,192 tokens, however small the task: in one of Cline's runs of `parse-duration`, of 25 requests, the sixteenth and the twenty-fifth were refused as too long for the model.

## Revisions

### 2026-12-07: the first results, and six processes a task left running

**Why now:** "Measured" left the results to a run of every agent on every task, once the fault the first runs found in the gateway was fixed. It is ([ADR 0028](0028-a-model-names-those-that-stand-in-for-it.md), revision "a request that offers tools to an Ollama server has its answer's time alone"), and the run was made that evening. It also showed what "a process that leaves the agent's process group itself is out of the eval's reach", under "What it leaves", can come to.

**The run,** on 2026-12-07 from 18:10 to 19:13 UTC, on the development machine, an M1 Pro with 16 GB, with Ollama 0.40.16 and the shipped model, against the stack of the changed tree (`make up`): the five agents on the eight tasks each, by the small-window recipes, with 300 s for a task. Its results are `evals/agents/results/standard.json` and the table, `evals/agents/RESULTS.md`.

- **29 of the 40 tasks passed:** Aider 7 of 8, Claude Code and Continue 6, Cline and Codex 5. `cart-total`, `median-report` and `stock-threshold` passed for every agent, and `parse-duration` for none.
- **Four tasks ended at the time limit:** Claude Code's `free-slots`, and Codex's `free-slots`, `parse-duration` and `split-row`.
- **No answer broke off:** of the 420 requests the gateway took, none ended as `StreamInterruptedError`, where the first runs had 12 of 170. Eight were refused as too long for the model's window, and are in no figure.
- **Code that never ends, twice, both on `split-row`:** the hidden tests on the files Continue left, and on those Codex left, ran to their own limit of 60 s and count as none run.
- **Not looked at: why each task failed.** The run's kept folders were under `/tmp`, which the restart below emptied.

**What the run left running.** Four minutes after the run's end the machine stopped answering, and restarted itself: a panic of its watchdog, at 19:17:36. The panic's report lists six processes named `Python`, started between 19:07:24 and 19:10:38, most of them half a minute after the one before, with no parent left, belonging to the terminal the run was started from, and holding 2.7 to 25.3 GB each by the report's count, 86.6 GB together, on a machine of 16 GB that had 46 swap files by then.

- **They were started inside Codex's run of `split-row`,** which lasted from 19:06:08 to its time limit at 19:11:08, when the runner ended Codex's process group. They ran on for six and a half minutes after that, and for more than four after the run's end.
- **What they were is worked out, not seen:** their command lines are in no log, and the kept folder is gone. The code Codex's model left for that task never ended (above), so six runs of the folder's tests on it, each started by a command of the model's, would be these.
- **The runner could not end them:** it ends the agent's process group, with SIGTERM and then SIGKILL (`end_group` in `evals/agents/runner.py`), and they were outside it. A sampler beside the run, which listed every ten seconds the processes whose command line named an agent or one of the eval's folders, never showed them.
- **They did not run on the eval's own interpreter,** whose processes are named `python3.13`, and which two wrappers put first on an agent's `PATH`. Not looked at: how another Python was reached.

**What changes with this revision:** the results and their table are committed, and the eval's README says, under "What runs on your machine", what was seen and what to watch. The runner is as it was: it ends an agent's process group, and nothing outside it.

**Known, and left:**

- **a command a model started can outlive its task and the run, and take the machine's memory:** seen once, with Codex, on a task whose code as the model wrote it never ended. Whether a command of Claude Code's, Cline's or Continue's leaves its agent's process group was not looked at: nothing of theirs was left at the panic;
- **nothing bounds what such a process takes:** the runner sets no limit on a process's memory or time, and a task's time limit ends the agent, not what the agent started elsewhere. Until the runner ends what a task started, whatever group it is in, a run of Codex on a model that writes such code can end as this one did.
