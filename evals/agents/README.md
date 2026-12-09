# The coding-agent eval

The eval runs each coding agent that the [recipes page](https://fatihrime.github.io/actio/guides/coding-agents/) has a recipe for, by that recipe, through the developer gateway of a running stack, on eight small Python tasks of its own, and reads each task's result from the files the agent left, by tests the agent never sees. What the agent printed, what its model said and how the agent ended decide nothing. Why it is made so is in [ADR 0053](https://fatihrime.github.io/actio/adr/0053-coding-agents-are-scored-by-the-files-they-leave/).

## What it measures, and what it doesn't

- **Eight small tasks:** a fault of one line, a fault at a boundary, a fault to find from its symptom in another file, a fault in a small algorithm, two functions to write from their docstrings, a small parser, and a feature across two files. Each is a few files of standard-library Python, every file under about 60 lines, so that a task begins well inside the shipped model's window of 8,192 tokens, beside an agent's own instructions. An agent that goes on asking for long enough outgrows that window all the same: the gateway then refuses its request as too long for the model, and the task is scored by the files as they are.
- **One attempt (pass@1):** each agent runs each task once on a model, with no second try, and with a time limit, 300 s unless `--limit` says otherwise. An agent still working at the limit is ended, recorded as `timeout`, and scored by its files all the same.
- **The figures:** for each agent, how many tasks passed, and over its tasks the medians of three figures, with the credits of all its tasks together:
    - **seconds**, from the agent's start to its end, or to the limit;
    - **requests** and **credits**, the gateway's own count: what `GET /api/key` says the key spent, before the agent started and after it ended. A request the gateway refused, or whose model failed, cost nothing and isn't among them, but for the three failures the gateway counts for what the model wrote: a call required and not made, an answer the provider refused for the model's use of tools, and a call of a tool by a model that was offered none. So an agent may have asked more often than its figure says.
- **What it doesn't measure:**
    - **tokens:** the gateway says none for a key, so the eval has none to say;
    - **more than one attempt:** with eight tasks, one task is 12.5 points of a pass rate, and one attempt says nothing of how often an agent does a task, which the recipes page saw vary from run to run;
    - **work on a large project:** every task is a few lines in a few files;
    - **the code beyond its hidden tests:** a task passes when its hidden tests pass, however its code reads.

## How to run it

It needs:

- **the stack running,** with `make up` or `make dev`, at <http://localhost:8080>, or at the address `--gateway` names;
- **an API key in `ACTIO_API_KEY`,** of an account on the plan `dev`, made as [API keys](https://fatihrime.github.io/actio/getting-started/#api-keys) says. Every answer counts against that account's usage limits, as any of its requests does;
- **the agents,** installed as their recipes say. Each one whose command is on PATH is run, in the recipes page's order: `claude`, `aider`, `cn`, `cline`, `codex`.

```sh
export ACTIO_API_KEY=act_…
make eval-agents
make eval-agents args="--agent aider --agent codex"
make eval-agents args="--model gemini-lite --agent codex --pause 60"
make eval-agents args="--task slug --keep /tmp/eval-look"
make eval-agents args=--help
```

`make eval-agents` runs `uv run python -m evals.agents`, from the repository's root. What its arguments do:

- **`--model NAME`:** the model to run on, by its name in the models file; without it, the file's `default`. The model must be in the file and in the gateway's list, `GET /v1/models`, else the run says which of the two it is missing from, and asks nothing more.
- **`--models-file PATH`:** the models file the stack reads. Without it, the one `ACTIO_MODELS_FILE` names, from the shell, or else `config/models.toml`, as `make preflight` finds it, with the API's own reader. `make eval-agents` doesn't read `.env`: under `make dev` with `ACTIO_MODELS_FILE` in `.env`, name that file here.
- **`--recipe small|whole`:** the recipes for the shipped model's small window, or the whole ones. Without it, a model whose `context_window` is under 32,768 tokens is run by the small-window recipes, any other by the whole ones. They differ for Claude Code, which is run with `--bare` for the small window, and for Codex, which has a profile of its own for each.
- **`--agent NAME`,** again for another: the agents to run. Without it, every one on PATH, and those that aren't are said and left out. One named and not on PATH stops the run before anything is asked.
- **`--task NAME`,** again for another: the tasks to run. A run of some tasks prints its lines and writes no results.
- **`--limit SECONDS`:** how long an agent has for a task, 300 unless given.
- **`--memory MEGABYTES`:** how much memory the processes of a task may hold together, 2,048 unless given. Over it, the task is ended as at its time limit, recorded as `memory`, and scored by its files all the same.
- **`--pause SECONDS`:** how long to wait between two tasks, 0 unless given: a free provider's limit of a minute is one reason.
- **`--keep DIR`:** keep each task's work folder and the agent's output under `DIR`, the key replaced by `act_…`, where otherwise a task's temporary folder is removed once it was scored. It is removed either way: when a task can't be kept, as under a `DIR` that can't be written, the run says so in one line and ends there, with status 1.
- **`--note TEXT`:** what the machine is, in your words, kept with the results.
- **`--results DIR`:** the folder of the results files, with `RESULTS.md` beside it, in the place of `evals/agents/results/`.
- **`--gateway URL`:** the stack's address, `http://localhost:8080` unless given.
- **`--table`:** write `RESULTS.md` from the results files, and run nothing. It needs no key.

Before the first task, the gateway is asked for its models, and the model one short question, so that a local model is loaded before the first task is timed. A key the gateway refuses, a model it doesn't offer, or a model that doesn't answer is one line, with the gateway's words, and the run ends with status 1, with no agent started. Before anything is asked, the system's processes are listed once: where they can't be, the run ends the same way, since it couldn't follow what a task starts. The key is never printed nor written: the results and the table hold none of it.

Ctrl-C ends a run, and so do a closed terminal and `kill`, which send it SIGHUP and SIGTERM: every process the task started is ended, whatever its group, the task's temporary folder is removed, kept first under `--keep` as any task's is, and no more results are written. The agents that had finished have their results by then, since each agent's block is written when its last task is scored. The run's status is 128 and the signal's number, 130 for Ctrl-C. A signal that was ignored when the run began stays ignored: under `nohup`, a terminal that closes doesn't end the run.

**On a free cloud provider,** as with the cloud example, `config/examples/free-cloud`, a run meets the provider's limits, and the results show them only in a task's seconds:

- **The minute:** `--pause 60` gives each task the provider's whole minute. An agent that asks often meets it within a task all the same: the gateway refuses for now, 429 with `Retry-After`, and what each agent does then is on the recipes page.
- **The day:** the run of 2026-12-08 on `gemini-lite`, the five agents on the eight tasks, was 360 requests, of the 500 a day the example states for that model, of which the gateway keeps to 450. So one such run fits a day, with little beside it.
- **Groq's models** have 8,000 tokens a minute in the example. Aider's task is two requests, once four, and it was run on `groq-small`. The other four agents don't fit that minute: a loop of Continue's, Cline's or Codex's waits within a task, and Claude Code's whole first request is more than the minute holds.
- **A key for the run alone:** a task's requests and credits are what its key spent while the task ran. Anything else asked with that key meanwhile is counted into the task.
- **`gemini-lite`'s section is of two days for it:** Aider's, Continue's and Cline's blocks are of the run of 2026-12-08, and Claude Code's and Codex's of 2026-12-09, when the two were run again alone, 172 requests, with a key made for that run. On 2026-12-08 requests that weren't its own had been counted into one of Claude Code's tasks, Codex's block had been run before the recipe's cloud profile had `goals = false`, and the model's day was used up before either could be run again.

**It is not part of `make check`,** and CI doesn't run it: it needs the agents, a stack and a model. `make check` runs its own tests, in `evals/agents/tests/`, which need none of them: they run the runner against stand-in agents and a stand-in gateway, and hold each task and each recipe to what it must be.

## What runs on your machine

**The eval runs the agents without a question, so commands a model writes run on this machine,** in a temporary folder, with the permissions each recipe gives its agent:

- **Claude Code** has the tools its recipe allows, with `--permission-mode acceptEdits`: `Read`, `Edit`, and `Bash` for the commands that begin with `python3`.
- **Codex** runs what its sandbox, `workspace-write`, allows: at its start it names the work folder, `/tmp` and `$TMPDIR` as the places it writes in.
- **Cline** runs a prompt given on its command line in its yolo mode, which its help says approves "a limited tool set for unsupervised runs" by itself, and calls "DANGEROUS: use only in sandboxed environments". In the recipe's looks it ran the model's commands without a question.
- **Continue's `cn`,** in print mode, ran its `Bash` tool, the model's commands, without a question in the recipe's looks.
- **Aider** runs none: it asks before it runs a command its model suggests, and `--yes-always` doesn't answer that question yes, as Aider 0.86.2's source reads. It edits the files it is handed, and commits.

A temporary folder keeps none of this out of the rest of the machine. Run it where that is acceptable.

**What a task starts is ended with it, and bounded.** On 2026-12-07 six Python processes that the model's commands had started during Codex's `split-row`, outside Codex's process group, ran on after the task and after the run, taking memory, until the machine of 16 GB stopped answering and restarted itself ([ADR 0053](https://fatihrime.github.io/actio/adr/0053-coding-agents-are-scored-by-the-files-they-leave/), the revisions "the first results, and six processes a task left running" and "the runner ends what a task started, whatever its group, and bounds what it may take"). Three of the four agents that run commands run them outside the agent's own process group, which was all the runner ended then. So the runner bounds every command it starts, an agent, a command its recipe runs first, an agent's `--version` and the hidden tests' run, three ways:

- **every process the command started is ended at its end:** every half second the runner lists the system's processes, and follows those the command started, by parent and by process group, whatever session or group they are in. When the command ends by itself, at its time limit or at a signal, each of them is ended, SIGTERM and then SIGKILL to what is left three seconds later;
- **its processes may hold `--memory` megabytes together,** 2,048 unless given: over that, the task is ended as at its time limit, recorded as `memory`, and scored by its files all the same. macOS takes no limit on a process's memory, so the runner adds up itself what they hold: macOS's physical footprint, which counts what was compressed or swapped, and on Linux the resident size and the swap;
- **every process it starts has the CPU time of its time limit,** an agent's 300 s unless `--limit` says otherwise, by the kernel's own limit, which each process inherits, whatever its group, and can't raise.

What is left: a process whose parent ended before any look saw it, in a group no look saw a process of, is out of reach of the first two, and has the CPU time alone; the memory is read every half second, so a task can be over its bound for that long, and a machine can be short of memory for other reasons than a task; on macOS the CPU time ends a process by SIGXCPU, which a process may ignore; and an agent whose own process used more CPU time than its task's time limit would be ended by it too. None of it is a container: the commands still run on the machine. After a task that ended as `timeout` or `memory`, `pgrep -fl -i python` shows what may be left of it.

The hidden tests are on that machine too. Nothing an agent is handed names the repository, but the tests are files on the same disk, and an agent runs as you do: one that searched the machine for them could read them, and only Codex's recipe has a sandbox. The eval doesn't guard against a model that sets out to cheat.

**A model's command can read the key.** Claude Code, Continue and Codex hand the variables they were given on to the commands they run, the key among them, and Cline keeps it in a file of the task's home. The eval itself never prints nor writes it, but a command could. So make a key for the eval alone, and revoke it afterwards.

## What each agent is run with beyond its recipe

Each agent runs as its recipe on the page writes it, in print mode, with the task's prompt, plus only what a run nobody watches needs. `evals/agents/tests/test_recipes.py` holds each recipe to the page's code blocks, so that the two can't part.

- **Every agent:**
    - **a home of its own for each task** (`HOME`), so that nothing of your own configuration, login or history is read or written, and each task starts as a first run;
    - **a clean environment:** `HOME`, `PATH`, `TERM` and `BROWSER=echo`, so that no agent opens a page in your browser, and the agent's own variables, and nothing else of the shell's. `PATH` is the shell's without the entries that lie inside the repository, such as the virtual environment's that `uv run` puts first, so that nothing an agent is handed says where the repository is, and with it the hidden tests;
    - **its stdin closed,** so that a question an agent asks ends at once, where it would wait for an answer nobody gives, and its output into a file;
    - **a work folder that is a fresh git repository,** with the task's files committed: Codex asks for one, and Aider commits its change. The commit's author is set in the repository's own config, since the home of its own has no git identity;
    - **`python3` and `python` that run the interpreter the eval runs on,** by two small wrappers first on its PATH, so that the model's own check and the eval's run on the same Python. They name the interpreter itself, outside the repository's virtual environment: the tasks need the standard library alone. A `.zprofile` and a `.profile` in its home put them first again for a login shell, whose system profile puts the system's folders first: Codex runs a model's command in a login zsh, and Continue's `cn` in a login bash, and both found the machine's own `python3` there before;
    - **a session, and so a process group, of its own,** and every process it starts followed, whatever its group: all of them are ended when the agent ends or meets the time limit, SIGTERM, and SIGKILL to what is left three seconds later. A process whose parent ended before any look saw it, in a group no look saw a process of, is out of reach;
    - **a bound on memory and on CPU time:** the processes of a task may hold `--memory` megabytes together, and each of them has the task's time limit of CPU time.
- **Claude Code:** `CLAUDE_CONFIG_DIR`, the `.claude` folder of the task's home, named outright, so that where it keeps its settings and login doesn't rest on how it looks its home folder up.
- **Aider:** the task's files named, and three switches after `--no-show-model-warnings`:
    - `--no-analytics`: each task's home makes each run a new installation, and Aider 0.86.2's source asks one new installation in ten whether anonymous analytics may be collected, which `--yes-always` answers yes;
    - `--no-check-update` and `--no-show-release-notes`, so that it asks the network for no newer version, and shows no release notes at a version's first run.
- **Continue:** the page's file as `actio.yaml` in the task's home.
- **Cline:** `cline auth`, the page's, into the task's home, before the task, neither timed nor counted in what the task cost. If it fails, the run stops there, in one line: every task of Cline's would fail for it, and not for its model.
- **Codex:** `CODEX_HOME`, the `.codex` folder of the task's home, named outright for the same reason as Claude Code's, which holds the page's profile, and for the small window its instructions file; and one line more at the profile's end, in its `[features]`: `plugins = false`. Each task's home is a new one, and at a start with a new home Codex asks GitHub for its plugins, with `git ls-remote` and a shallow fetch of `https://github.com/openai/plugins.git`, which the line turns off, so that a task asks the network for nothing but its model.

Each agent's version is asked once, with `--version`, in the same clean environment and a home of its own, and kept as the last line it printed that isn't empty.

## How a task is made, and scored

A task is a folder of `evals/agents/tasks/`:

- `task.toml`: `about`, one line for a person; `prompt`, what every agent is told, word for word; and `files`, the files of `repo/` that an agent without tools of its own, Aider, is handed by name;
- `repo/`: what the agent gets, a few small files of standard-library Python;
- `hidden/test_hidden_*.py`: `unittest` tests the agent never sees;
- `solution/`: the files of `repo/` as a right answer leaves them, those that differ alone.

How a task is run and scored:

1. A temporary folder is made, with the agent's home and the two profiles in it, the wrappers, and the work folder, a copy of `repo/` committed to a new git repository. The hidden tests are nowhere in it, and no path inside the repository is in anything the agent is handed.
2. What the key has spent is read, and the agent is started, by its recipe.
3. When it has ended, or was ended at the time limit or for its memory, what the key has spent is read again until two reads a second apart agree, ten seconds at the most: the key's row is written a moment after an answer ends. The difference is the task's requests and credits.
4. The work folder's files are compared with `repo/`, files and folders whose names begin with a dot aside, an agent's own and git's, and Python's caches: the run is `changed` when they differ.
5. The hidden tests are copied into the work folder, in the place of whatever the agent left at their names, and run there, on the eval's own interpreter, which reads no compiled file the agent's run left. The task passed when every one of them ran and passed, and one at least ran.

## How to add a task

1. Make its folder under `evals/agents/tasks/`, named as `--task` will name it, with the four parts above. Write it from scratch, about a fictional bicycle shop and its workshop, as the repository's demo content is: copy nothing from a benchmark or another project.
2. Keep `repo/` small, every file under about 60 lines, standard library only, no syntax newer than Python 3.10, and no file whose name begins with a dot. No task needs a new file.
3. State in the prompt, or in the files' own docstrings, everything the hidden tests check, and have them check nothing more. Where the task has visible tests, they are `unittest` ones named `test_<module>.py`, and the prompt ends with "python3 -m unittest runs the folder's tests."
4. Add it to the list below, and run `uv run pytest evals/agents/tests`: each task's hidden tests must fail on the task as given and pass with `solution/` laid over it, and its visible tests pass with the solution too.

The tasks' files are data, not the repository's code: some are wrong on purpose. Ruff formats them and judges nothing of them, mypy leaves them out, and pytest never collects them. A results file written before a task was added has no run of it, which the table says.

## The tasks

- **`cart-total`:** a cart's total leaves each item's quantity out, a fault of one line, with visible tests.
- **`discount-boundary`:** an order's discount compares with `>` where it must compare with `>=`, at 10 and at 50 of an item.
- **`free-slots`:** a workshop's free time in a day, as given wrong when two bookings overlap, touch, or one lies inside another, with a visible test that passes as given.
- **`median-report`:** a report says the wrong median for an even number of rides, and the fault is in the other file, `stats.py`, which the prompt doesn't name.
- **`parse-duration`:** a function to write from its docstring, which reads a duration such as `1h30m` and refuses what isn't one.
- **`slug`:** a function to write from its docstring, which makes a page's title into the last part of its address.
- **`split-row`:** a row's fields, split at its commas, where a field in double quotes may hold a comma, with visible tests.
- **`stock-threshold`:** a feature across two files, a threshold for the parts low in stock and an option of a command that hands it on, with a visible test that passes as given.

## Where the results are

A run of every task writes the model's results file, `evals/agents/results/<model>.json`, in the place of the blocks of the agents it ran, and keeps the other agents' blocks, so that one agent can be run again alone. Each block says the agent's version, the recipe, when it was run, in UTC, the time limit, the memory its tasks had (`memory_mb`, which the table doesn't show, and a block written before 2026-12-08 hasn't), the pause, the note, the system and machine as Python's `platform` names them, and each task's run: whether it passed, how the agent ended (`exit 0`, `signal 9`, `timeout`, `memory`), its seconds, requests and credits, whether it changed the files, and how many hidden tests ran and failed. Nothing else of the machine, no path, and no key.

`RESULTS.md`, beside the results folder, is written from every results file after a run that wrote one, and by `--table`. A test holds it to the results files.

## Not supported

Windows: the eval runs on macOS and Linux. The agents' versions move, and a result is the version's it names.
