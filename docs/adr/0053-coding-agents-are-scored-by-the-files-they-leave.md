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

### 2026-12-08: the runner ends what a task started, whatever its group, and bounds what it may take

**Why now:** the revision of 2026-12-07 left "a command a model started can outlive its task and the run" known, and not looked at for any agent but Codex. A look on the evening of 2026-12-07 found where each agent's commands run, and that three of the four agents that run commands put them where the runner didn't reach.

**What the look found,** on 2026-12-07 from 20:58 to 21:13 UTC, on macOS 27.2 on an M1 Pro, through the eval's own runner and the shipped model:

- **Where each agent's command runs:** a task whose prompt asked to run `python3 where.py`, a script that wrote down its own process, group, session, interpreter and PATH. Aider runs none.

    | Agent | The command's process group | Its session | Which `python3` |
    |---|---|---|---|
    | Codex 0.174.0 | its own: the command leads it | its own | `/usr/local/bin/python3`, 3.14, a process named `Python`: not the eval's wrapper |
    | Claude Code 2.1.337 | its own, led by a `zsh -c` it starts | its own | the wrapper, 3.13.18 |
    | Cline 3.0.76 | its own | its own | the wrapper |
    | Continue's `cn` 1.5.47 | `cn`'s own, or one of its own where the model wrote `timeout 900 python3 …` | `cn`'s | `/usr/local/bin/python3`, 3.14: not the wrapper |

- **What is left at the time limit:** Codex on a command that sleeps 900 s, with `--limit 20`: the runner ended Codex's group at 20.0 s, and the command, in its session of its own, was left running, launchd its parent, until it was ended by hand. That is the mechanism of the crash of 2026-12-07, made again harmlessly. Codex, when it ends by itself, ends such a command itself; Claude Code and Cline, ended at the limit by the runner's SIGTERM, ended theirs within the three seconds of grace, in these runs.
- **Why two agents passed the wrappers by:** Codex runs a command as `/bin/zsh -lc '…'` and `cn` as `/bin/bash -l -c '…'`, login shells, whose system profile, `/etc/zprofile` or `/etc/profile`, builds PATH again with the system's folders first: `path_helper` on macOS, and Debian's `/etc/profile` sets PATH as well. With a `.zprofile` and a `.profile` in the task's home that put the wrappers' folder first again, both agents' `python3` was the wrapper, 3.13.18.
- **A command the model's shell put in the background,** `python3 where.py 600 > out.txt 2>&1 &` under Codex, was gone at once with its shell: nothing was left.
- **Which limits macOS enforces,** on a child started as `/bin/sh -c 'ulimit …; exec "$@"'`:

    - `ulimit -t 2`: a process that spins is ended by SIGXCPU, signal 24, after 2.0 s, and so is a grandchild in a session of its own whose parent is gone; four threads that spin, with 4 s, at 1.0 s, the threads' time counted together; a process that sleeps 6 s is untouched; and a process deaf to SIGXCPU runs on, past the hard limit too, still there at 30 s;
    - memory: `setrlimit` refuses `RLIMIT_AS`, `RLIMIT_DATA` and `RLIMIT_RSS` alike ("current limit exceeds maximum limit"; in the shell "cannot modify limit: Invalid argument"), and the child took 1.5 GB. macOS takes no limit on memory: its manual, `man 2 setrlimit`, names none but `RLIMIT_RSS`, as a preference.

- **What a listing costs, and what macOS says a process holds:** `ps -A` with each process's pid, parent, group, resident size, state, start and command took 30 ms for 596 processes. libproc's `proc_pid_rusage` says a process's physical footprint in microseconds, 3 ms for all 596, and fails for a process that is gone and for another user's. The footprint counts what was compressed or swapped, and `ps`'s resident size doesn't: a child with 200 MB of zeroes never written had a footprint of 216 MB, and 135 MB resident. The panic's 86.6 GB on a machine of 16 GB was such a count, so a bound on the resident size alone would stop growing under pressure, and never be met.
- **What the agents hold:** each agent with what it started, 110 to 330 MB resident in these runs.

**What changes:** the runner bounds every command it starts, an agent, a command its recipe runs first, an agent's `--version` and the hidden tests' run, in five ways. What is about processes and nothing of the eval is a module of its own, `evals/agents/processes.py`, on the standard library alone.

1. **A command's processes are followed, by parent and by process group.** Every half second the runner lists the system's processes, with `ps` on macOS and from `/proc` on Linux, since neither way holds on both: BusyBox's `ps` has no start, and a slim Debian image has no `ps`. A process is known by its pid and when it started. The command's family is its own process and every process whose parent is a member, or whose group a member is in, or was in at the look before, so that one whose parent ended between two looks is still found; never the runner, nor a process of its group, nor pid 0 or 1. One listing is made before the first agent starts: where it fails, the run ends in one line, with nothing asked. Chosen over following the group alone, since three agents give every command a group of its own, and over a container for each task, which is still more than an eval of one person's laptop wants: an image for each agent, its login and version kept in step, and the gateway reached from inside.
2. **At a command's end, however it ends, every process of its family is ended:** when it ended by itself, at its time limit, at a signal, and at rule 3's bound. A last look, SIGTERM to every group a member is in, and three seconds later SIGKILL to every group a member is still in, by a look made then; the agent reaped, and a wait until no member is left, in which a zombie counts as gone. A group is signalled only on the evidence of a listing made in the ending or at the look before it, never one remembered from long ago, since a group's number is given to another process in time; and the agent's own group while the runner hasn't reaped the agent, whose pid, and so its group's number, is its own until then, and after that only when a member is in it. A listing that fails is never read as "nothing is left": when the ending's own fails, the groups the look before found are signalled, if that look worked, and if it didn't, the agent's own group alone, which is all that was signalled before this revision. The family knows the agent's own group from the start, so that a process in it is found even when the first look failed and the agent has been reaped by the next.
3. **A task's processes may hold `--memory` megabytes together,** 2,048 unless given: what they hold is macOS's physical footprint, and on Linux the resident size and the swap. Over it, at a look, the command is ended as at its time limit, and recorded as `memory`, or `pass (memory)` in the table when its files pass; a task ended so is scored by its files like any other, and a command a recipe runs first stops the run as any that fails does. Each agent's block of the results says `memory_mb` beside `limit_s`. The runner watches it itself since macOS takes no limit on memory, and the bound is the whole task's rather than one process's, since a task has a time limit and a memory limit and both end it the same way. 2,048: the agents held 110 to 330 MB with their commands, the tasks are a few small files, and a machine of 8 GB that runs the stack and a model too survives it.
4. **Every process a command starts has the CPU time of the command's time limit,** in whole seconds, rounded up: the eval's own interpreter, started in the command's place, sets the limit and becomes the command by `execve`, with exactly the environment the command was given, and the signals Python ignores for itself set back to their defaults, as `subprocess` sets them back for what it starts. The limit is the kernel's: every process the command starts inherits it, whatever its session or group, and can't raise it, so it bounds a process the looks never saw. `execve` keeps the pid, so the agent's pid and group are the ones the runner started. Chosen over `preexec_fn`, which Python's documentation calls unsafe in a process with threads, and over a shell's `ulimit -t` before an `exec`, which was built first, with `env -u` after it to take out the variables the shell adds. Through the shell and `env`, a command whose path holds `=` wasn't run: `env` read the path as an assignment and ended with status 127, measured, so that for a person whose interpreter lies in such a folder every run of the hidden tests would count as none run, and nothing would say why. A command on PATH that can't be executed, such as a script whose interpreter is gone, became a status 127 of every task, recorded as the model's, where it is one line that ends the run. And the limit rested on what `/bin/sh` is, which variables it adds and whether its `ulimit -t` sets the hard limit too. A command that isn't on its PATH is refused before anything is started, and one that can't be executed is said through a pipe, as `subprocess` says it: either is one line, as before this revision.
5. **A login shell in a task's home finds the wrappers first:** a `.zprofile` and a `.profile` there put the wrappers' folder first on PATH again, after the system's profile.

**Known, and left:**

- **a process whose parent ended before any look saw it, in a group no look saw a process of,** is out of reach of the ending and of the memory bound: it has the CPU time alone. A look is every half second. It was not seen with any of the five agents;
- **memory is read every half second:** a task's processes can be over the bound for that long, and a machine can be short of memory for other reasons;
- **the CPU time is a soft limit on macOS in effect:** a process deaf to SIGXCPU runs on. A model's Python isn't deaf to it;
- **the CPU time holds for the agent too:** an agent whose own process used more CPU time than its task's time limit would be ended by it, as `signal 24`;
- **the results committed on 2026-12-07 were run before this revision:** Codex's and Continue's commands ran on the machine's own `python3` there, 3.14, and not on the eval's;
- **a model's command can read the key:** the look's script wrote down the names of its environment's variables, and under Claude Code, Continue and Codex the key's was among them; Cline keeps the key in a file of the task's home. The eval never prints nor writes it, and its README says to make a key for the eval alone and to revoke it afterwards;
- **Codex asks GitHub for its plugins at each start,** a `git ls-remote` and a shallow fetch into its home, which is new for each task: seen beside every one of its runs, counted in a task's seconds, and not the model's doing;
- **still no container:** the commands run on the machine.

**Measured after the change,** on 2026-12-07 from 21:54 to 23:18 UTC, on the same machine, with the stack as `make up` runs it and the shipped model. The agents' runs went through the changed runner, from 22:42 on, with a sampler beside each that wrote down every process the run started:

- **Codex on the command that sleeps 900 s, with `--limit 20`:** ended as `timeout` at 20.0 s, and the command, in its session of its own, was gone with Codex. Nothing was left running five seconds after the run, where the same run had left the command before the change.
- **Which `python3`:** Codex's command and Continue's ran on the eval's interpreter, 3.13.18, Codex's in a session of its own as before, each with 120 s of CPU time, soft and hard, under `--limit 120`.
- **Memory:** Codex on a command that takes 50 MB every quarter of a second, up to a cap of 1.5 GB, with `--memory 400`: the task was ended as `memory` after 11.1 s, 2.2 s after the command began, when it held 450 MB by its own count; scored by its files, `pass (memory)`; nothing was left.
- **The eval's own tasks:** Codex on `split-row`, the task of 2026-12-07, passed this time, in 43.7 s and 14 requests, its code ending. All five agents on `cart-total`, Claude Code 2.1.339 by then: five of five, in 10.8 to 30.8 s, as before the change. Nothing was left after either run: no process whose command line named one of the eval's folders, and no process named `python` that wasn't there before.
- **Three agents at their time limit, on a task of the eval's own:** all five on `parse-duration` with `--limit 90`, from 23:11 UTC: Claude Code, Cline and Codex were ended as `timeout` at 90.0 s each, and nothing of theirs was left. The sampler saw that run's processes in 59 process groups.
- **The agents' own CPU time,** which the limit of rule 4 holds for too, in that run: Claude Code 0.7 s, Codex 0.4 s and Cline 2.5 s of CPU in their 90 s, Continue 1.0 s in 37 s, and Aider 6.1 s in 23 s, most of it its start. None is near the time its task has.
- **Not seen:** a task of the eval's own whose code never ends, as `split-row`'s didn't on 2026-12-07. The ending and the bound were shown on commands made for them.
- **What a look and a start cost:** the module's own listing, 300 times while processes came, became zombies and went: 16 ms at the median, 107 ms at the worst, of some 600 processes, and none failed. A command started through the eval's interpreter, `/usr/bin/true`: 17 ms at the median, where a shell and `env` took 7 ms.
- **The eval's own tests:** 143, where there were 93, which need no agent, stack or model: on macOS, and before the hand-over in a Linux container too, Debian with Python 3.13.18, as a user who isn't root, where all 143 passed.
- **Mistakes planted** in a copy of the tree, one at a time, each with the tests that should notice it:
    - **a first run, of 56:** 52 failed a test. Of the four that failed none, three showed something missing: a listing that doesn't hold the process that made it was taken; a command's pid was still taken for the command once the runner had reaped it; and with the launcher's pipe left open in the command, the runner read for as long as the command ran, so that the tests didn't end in time, where one should fail. Each has its test since;
    - **the fourth is no mistake:** a command that isn't on PATH, handed to the launcher all the same, fails there with the same words, and the run ends in the same line;
    - **a last run, of 58, on the tree as it is:** 57 failed a test, and the one that failed none is that fourth.

### 2026-12-08: the eval on the cloud example, the shipped model's run again, and two lines for Codex

**Why now:** the results committed on 2026-12-07 were run before the runner bounded what a task starts (the revision before this one, "Known, and left"), and only on the shipped model: the whole recipes, for a model with room, had never been run by the eval. Both runs were made on 2026-12-08, and they changed two things of Codex's recipe.

**What changes:**

1. **The eval gives Codex's profile one line more than the page's,** `plugins = false`, the last of its `[features]` (`CODEX_UNATTENDED` in `evals/agents/recipes.py`). At a start with a new home, which every task's is, Codex asks GitHub for its plugins, `git ls-remote https://github.com/openai/plugins.git HEAD` and a shallow fetch of that repository into its home: the revision before this one left that known. Measured: with the page's profile, Codex 0.174.0 ran those commands for 8 s beside a task that asked one short question, and 0.144.5 left the same folder, `.codex/.tmp/plugins`; with the line, neither ran them nor left it; and each version's first request to the gateway, written down by a server between, had the same tools and the same messages with the line and without.
    - **In the page's profile.** Not chosen: the recipe doesn't need the line to work, and under the profile it would turn off a person's own plugins.
    - **In the eval alone,** with a paragraph on the page that says what Codex asks and which line stops it. Chosen: a run nobody watches asks the network for nothing but its model, as Aider's three switches are there for. A test holds the profile to the page's, byte for byte, with that one line after it, and reads it as Codex does, so that the line is `[features]`'s whatever table the page's profile ends with.
2. **The cloud example's profile for Codex has `goals = false` too,** on the recipes page and so in the eval. The eval's run on `gemini-lite` found why: with Codex's goals offered, a model that calls `create_goal` ends a session of Codex 0.174.0's at the gateway. What Codex sends, how it was made again and what the gateway answers is in [ADR 0052](0052-a-response-is-asked-and-streamed-as-a-chat-completion-is.md), revision of this day.
3. **Codex's instructions for the shipped model stay as they are.** The recipes page saw the model say that it had fixed a file it hadn't, in three of twelve runs of the page's task, and [ADR 0052](0052-a-response-is-asked-and-streamed-as-a-chat-completion-is.md) left the wording to the eval's figures. In the eval's two whole runs with these instructions, twelve of Codex's sixteen tasks ended by themselves with status 0, and the files of all twelve passed; the other four were three at the time limit on 2026-12-07 and one that ended with Codex's own error, the model at its longest answer. Four more runs of the page's task on 2026-12-08, two with each version of Codex, fixed the file each time. One attempt at eight tasks can't tell one wording from another by a task or two, so none was tried against it.
4. **The table says a pause once where every agent of a model had the same,** "Each agent waited 60 s between two tasks.", where it said it once for each agent.

**How the cloud example was run:**

- **`gemini-lite`, by all five agents, with `--pause 60`.** The model has 15 requests a minute on a free account, and a task that begins with the minute before it used up measures the task before as much as itself.
- **`groq-small`, by Aider alone.** Groq's models have 8,000 tokens a minute in the example: Aider's task is two requests, and was four once. A loop of the other four doesn't fit that minute without waits, as the recipes page saw on its one small task: each of Cline's four requests waited 9 to 24 s first, and two of Continue's five; one request of Codex's with its own instructions is nearly all of the minute, and Claude Code's whole first request more than it holds.
- **Not `groq-large`:** the example has two models stand in for it, so a task's answers could be another model's. **Not `gemini-flash`:** 20 requests a day.
- **The shipped model's run beside the cloud run,** each with a key of its own, since a task's requests and credits are what its key spent meanwhile. The cloud run's agents wait on the network, and the stack ran the cloud example's models file, whose `standard` is the shipped file's.

**Measured,** on 2026-12-08, on the development machine, an M1 Pro with 16 GB, with Ollama 0.40.16; Claude Code 2.1.339, Aider 0.86.2, Continue's `cn` 1.5.47, Cline 3.0.76 and Codex 0.174.0; times are UTC. Every run is one attempt.

- **The shipped model, 08:47 to 09:36,** the five agents on the eight tasks, by the small-window recipes, 300 s a task: its results replace those of 2026-12-07 in `evals/agents/results/standard.json`.
    - **29 of the 40 tasks passed,** as on 2026-12-07, spread otherwise: Aider 7 of 8 and Codex 7, where Codex had 5; Continue 6; Claude Code 5, where it had 6; Cline 4, where it had 5. `cart-total` and `median-report` passed for every agent, and `parse-duration` for none.
    - **No task ended at its time limit or for its memory,** where four had ended at the limit. Four ended with status 1 by the agent itself, none of them passing.
    - **No command a model wrote was seen on the machine's own Python:** a sampler beside the run, which listed the run's processes every quarter of a second, saw none of it, where Codex's and Continue's commands had run on it before the two profiles. A process that came and went between two of its looks it didn't see.
    - **The API's log:** 383 requests with the run's key. 376 were answered, and seven were refused as too long for the model's window; none broke off, and none was a server away or an answer cut at its time.
- **`gemini-lite`, 08:46 to 10:00,** the five agents on the eight tasks, by the whole recipes, a minute between two tasks: 360 requests.
    - **All 40 tasks passed.** A task took Aider 7.1 to 16.0 s, Continue 14.6 to 65.0, Claude Code 16.4 to 86.0, Codex 22.4 to 104.9 and Cline 26.8 to 211.6.
    - **Three tasks passed and ended with status 1.** Two were Cline's, while the Gemini API was too busy: Cline said "provider error — retrying (attempt 1/3)", then the gateway's words for a server that can't be reached, and ended, its files right by then. One was Codex's, at the request the gateway refused for the item of its goals (above).
    - **What the requests met,** by the API's log: 22 answered 503 for a server away, eight of them exactly 30.0 s after they were asked, the example's time for the Gemini API to begin, and fourteen within 0.4 to 14.1 s; eight streams of Codex's that broke off within 4.4 s; three requests of Claude Code's that the Gemini API refused itself for a limit of a minute, with waits of 20 to 24 s, and the three after them, which the gateway refused for now with those waits; and the one 400. The agents asked again after each of these but the 400, and Cline gave two tasks up after one.
    - **In a single task before the run,** all five agents on `cart-total` with no pause, from 08:36: five of five. Claude Code's took 162.5 s, two of its nine requests ending as a server away after 30.0 s; Codex met the gateway's refusal for now twice, for the model's requests of a minute, with waits of 2 s and 3 s, and asked again after each.
- **`groq-small`, 09:38 to 09:46,** Aider on the eight tasks, a minute between two tasks: seven passed, each task in 4.2 to 6.4 s, 18 requests in all, none refused. `split-row` failed.
- **A long call of a tool, at each cloud provider:** both send it whole, with nothing on the stream while the model writes it, 9.7 to 12.7 s for calls of some 4,000 to 5,400 tokens at `gemini-lite`. What that means for the times a server is given is in [ADR 0028](0028-a-model-names-those-that-stand-in-for-it.md), revision of this day. Nothing was seen cut for it.
- **`cline auth` asks the gateway nothing:** between Continue's last request and Cline's first, the API's log has the runner's own reads of the key's spending and nothing else.
- **Mistakes planted** in a copy of the tree, one at a time, against the tests of the changes to the source: twelve, and each failed a test. Seven were of the line the eval adds, turned on, left out, put first, given to one recipe alone, and two in which the page's profile changes and the eval follows it, so that the line lands in another table, or is there twice, which the test that reads the file as Codex does is there for. One put Codex's goals back into the cloud example's profile. Four were of the table's sentence on a pause, each failing its own test when that test was run alone.

**Known, and left:**

- **`gemini-lite`'s table has four agents, and Codex's block there was run before `goals = false`.** Claude Code's block of that run isn't committed: two requests of a look of mine, asked with the run's key while its `median-report` ran, are in that task's requests and credits. By 10:10 the gateway's count of the model's requests of a day was spent, more than 480 having been asked of it since 08:33, the run's and those of the looks around it, so neither block could be run again that day. Both are to be run on the provider's next day;
- **a run counts what its key spent,** so a key that anything else asks with gives a task requests that aren't its own. The eval's README says to make a key for the run alone;
- **one whole run on a free `gemini-lite` fits a day:** 360 requests of the 450 the gateway keeps to;
- **on a free account the provider's state is in every figure:** in this run the Gemini API was too busy at times between 09:17 and 09:43, and a task's seconds hold each try that failed;
- **the eval was not run with real agents on Linux,** as before: its own tests are.

### 2026-12-09: Claude Code's and Codex's blocks on `gemini-lite`, run again

**Why now:** the revision before this one left `gemini-lite`'s table with four agents, and Codex's block there from before the cloud profile had `goals = false`: the model's day was spent before either could be run again. The Gemini API's day started over at 08:00 UTC.

**The run,** on 2026-12-09 from 09:25 to 09:48 UTC, on the same machine, with the stack on the cloud example: `make eval-agents args="--model gemini-lite --models-file config/examples/free-cloud/models.toml --agent claude --agent codex --pause 60"`, by the whole recipes, Claude Code 2.1.340, which had updated itself since the day before, and Codex 0.174.0. The key was made for the run and revoked after it, and nothing else was asked of the model meanwhile. A run replaces the blocks of the agents it ran and keeps the others, so Aider's, Continue's and Cline's blocks stay those of 2026-12-08.

- **All sixteen tasks passed, each ending with status 0.** A task took Claude Code 17.0 to 79.0 s and 7 to 18 requests, and Codex 9.6 to 30.0 s and 6 to 16 requests. On 2026-12-08 a task had taken Claude Code 16.4 to 86.0 s and Codex 22.4 to 104.9 s.
- **The API's log has 172 requests with the run's key:** the runner's question, 90 of Claude Code's and 81 of Codex's.
    - **Codex's 81 were all answered.** No stream broke off, where eight had on 2026-12-08, none was answered 503, and none was the 400 that its goals had brought ([ADR 0052](0052-a-response-is-asked-and-streamed-as-a-chat-completion-is.md), revision of this day). In one task the model called `apply_patch`, which Codex refused as a call it doesn't support, and the model wrote the file another way.
    - **Of Claude Code's 90, 84 were answered,** one of them by a stream that broke off 2.8 s after it was asked. The Gemini API refused three itself, each within 0.4 s: the first named no wait that the gateway noted, and the other two waits of 9 s and of 17 s, to the next minute by the clock. The gateway refused two for now, the request after each of those two, with the provider's wait; and one was answered 503 after 1.5 s, the model's server away or too busy. Claude Code printed nothing of any, and asked again after each. The 83 that cost something are its tasks' requests in the results file.
    - **The three refusals, by the provider's own count of tokens.** They were the 11th and the 13th request asked in one minute by the clock, and the 13th in another, under the model's 15. The ledger's rows, which keep what the provider counted, say that the requests answered in that minute had read 194,099, 214,164 and 238,292 tokens by then, 146,318, 162,553 and 184,847 of them from the provider's cache, and each of Claude Code's 83 counted requests read 18,643 to 22,217: near the account's 250,000 tokens a minute, if the provider counts those from its cache against it, which was not measured. The refusals' own words were not kept, as on 2026-12-08.
- **The table's line for the model** says "Run from 2026-12-08 to 2026-12-09 (UTC)", and its section has five agents.

**What changes:** `evals/agents/results/gemini-lite.json`, Claude Code's block new and Codex's replaced, and the table written from it. The eval's README and the recipes page say which run the table has, and what the second run met. Nothing of the source changes, and no test: `evals/agents/tests/test_results.py` holds the committed table to the committed files, as before.

**Known, and left:**

- **`gemini-lite`'s section is of two days,** three agents' blocks of 2026-12-08 and two of 2026-12-09, and the provider's state is in each: Codex's eight streams that broke off were the first day's, and its 9.6 to 30.0 s a task the second's. The section's seconds compare two agents of one day, and less so two of different days;
- **Claude Code's two sections are of two versions:** 2.1.339 on the shipped model and 2.1.340 on `gemini-lite`. It updates itself, and the eval runs the one on PATH;
- **On a free `gemini-lite` the provider refuses requests of Claude Code's within a task,** three times in each of its two runs, a minute between two tasks. Most likely for its tokens of a minute, if it counts those it reads from its cache, which was not measured; and the first refusal of 2026-12-09 came at some 216,000 tokens of that minute by the provider's own count, the refused request taken at its largest. Actio's own count of the model's tokens of a minute had room for each of those requests, or the gateway would have refused them itself: it is a bucket that refills steadily, full again after a minute's pause, where each wait the provider named on 2026-12-09 ended at the next minute by the clock ([ADR 0030](0030-the-providers-budgets-are-counted.md), "Known, and left": a question may be let through that its provider refuses). Such a request is answered 503, and where the provider named a wait, the one after it 429 with that wait, which Claude Code waits out;
- **as before:** one attempt at each task, and no run with real agents on Linux.
