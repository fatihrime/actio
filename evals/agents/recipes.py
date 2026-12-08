"""The coding agents the eval runs, each by its recipe on `docs/guides/coding-agents.md`.

An agent is a row of plain data, `Agent`: the command it is found by on PATH, which
`--agent` names too, its name as the page has it, and a function that writes its recipe
for one task, `Run`, from what the task and the model give it, `Setting`. The runner
does the rest the same way for every agent, so that a stand-in of the tests goes through
the very path the five go through.

A recipe is the page's, as it is written there for print mode, plus only what a run
nobody watches needs: a home of its own, a clean environment and the rest of what the
runner gives every agent, and for each agent what `AIDER_UNATTENDED`, `CODEX_UNATTENDED`
and the functions below add, each with its reason. `evals/agents/tests/test_recipes.py` holds each recipe to the
page's code blocks, byte for byte where it is a file and word for word where it is a
command or a variable, so that a change to the page that the eval doesn't follow, or
the other way round, fails there.
"""

from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from pathlib import Path
from typing import Literal

type Recipe = Literal["small", "whole"]
"""Which of the page's recipes an agent is run by: the one for the shipped model's small
window, or the one for a model with room. They differ for Claude Code and Codex alone."""


@dataclass(frozen=True)
class Setting:
    """What a recipe is written with, for one task."""

    base: str
    """The gateway's address, without a path: `http://localhost:8080`."""
    key: str = field(repr=False)
    model: str
    """The model's name, as `GET /v1/models` lists it."""
    window: int
    """The model's window, its `context_window` in the models file."""
    recipe: Recipe
    prompt: str
    files: tuple[str, ...]
    """The files of the task an agent without tools of its own is handed by name."""
    home: Path
    """The agent's home for this task."""


@dataclass(frozen=True)
class Run:
    """How an agent is run on one task."""

    command: tuple[str, ...]
    env: Mapping[str, str] = field(default_factory=dict)
    """The agent's own variables, beside the clean environment the runner gives every
    agent."""
    files: Mapping[str, str] = field(default_factory=dict)
    """Files written into the agent's home before it starts, by their path from it."""
    before: tuple[tuple[str, ...], ...] = ()
    """Commands run before the task, in the work folder, untimed and not counted in what
    the task cost."""


@dataclass(frozen=True)
class Agent:
    """An agent the eval can run."""

    name: str
    """The command it is found by on PATH, and the name `--agent` takes."""
    title: str
    """Its name as the recipes page has it, one of the page's headings."""
    recipe: Callable[[Setting], Run]


def claude(setting: Setting) -> Run:
    """Claude Code: the page's five variables, and its print mode, with `--bare` for the
    small window, where its whole first request doesn't fit. `CLAUDE_CONFIG_DIR` keeps
    its settings, login and history in the task's home."""
    bare = ("--bare",) if setting.recipe == "small" else ()
    return Run(
        command=(
            "claude",
            *bare,
            "-p",
            setting.prompt,
            "--permission-mode",
            "acceptEdits",
            "--allowedTools",
            "Read",
            "Edit",
            "Bash(python3:*)",
        ),
        env={
            "ANTHROPIC_BASE_URL": setting.base,
            "ANTHROPIC_AUTH_TOKEN": setting.key,
            "ANTHROPIC_MODEL": setting.model,
            "CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS": "1",
            "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
            "CLAUDE_CONFIG_DIR": str(setting.home / ".claude"),
        },
    )


AIDER_UNATTENDED = ("--no-analytics", "--no-check-update", "--no-show-release-notes")
"""What Aider is run with beyond its recipe, so that a run nobody watches asks nothing
and asks the network for nothing but the model. Every task has a home of its own, so
each run is a new installation, and Aider 0.86.2's source asks one new installation in
ten whether anonymous analytics may be collected, which `--yes-always` answers yes:
`--no-analytics` keeps it from asking. The other two keep it from asking the network for
a newer version, and from showing its release notes at a version's first run."""


def aider(setting: Setting) -> Run:
    """Aider: the page's two variables, its command for print mode, with the task's
    files named, and `AIDER_UNATTENDED`."""
    return Run(
        command=(
            "aider",
            "--model",
            f"openai/{setting.model}",
            "--no-show-model-warnings",
            *AIDER_UNATTENDED,
            "--yes-always",
            "--message",
            setting.prompt,
            *setting.files,
        ),
        env={"OPENAI_API_BASE": f"{setting.base}/v1", "OPENAI_API_KEY": setting.key},
    )


def continue_config(model: str, base: str) -> str:
    """Continue's file, as the page writes it, for a model. It names the key as a secret
    that `cn` reads from the variable `ACTIO_API_KEY`, so that the file holds no key."""
    return (
        "name: Actio\n"
        "version: 1.0.0\n"
        "schema: v1\n"
        "models:\n"
        f"  - name: {model}\n"
        "    provider: openai\n"
        f"    model: {model}\n"
        f"    apiBase: {base}/v1\n"
        "    apiKey: ${{ secrets.ACTIO_API_KEY }}\n"
    )


def continue_cli(setting: Setting) -> Run:
    """Continue's `cn`: the page's file, in the task's home, the key in its variable, and
    its command for print mode."""
    config = setting.home / "actio.yaml"
    return Run(
        command=(
            "cn",
            "--config",
            str(config),
            "-p",
            setting.prompt,
            "--allow",
            "Edit",
            "--allow",
            "Write",
        ),
        env={"ACTIO_API_KEY": setting.key},
        files={"actio.yaml": continue_config(setting.model, setting.base)},
    )


def cline(setting: Setting) -> Run:
    """Cline: the page's `cline auth`, which keeps the key in Cline's folder of the
    task's home, and then the prompt on the command line."""
    return Run(
        command=("cline", setting.prompt),
        before=(
            (
                "cline",
                "auth",
                "-p",
                "openai",
                "-k",
                setting.key,
                "-m",
                setting.model,
                "-b",
                f"{setting.base}/v1",
            ),
        ),
    )


CODEX_INSTRUCTIONS = (
    "You are a coding agent in a terminal. Use exec_command to run shell commands in the "
    "working folder. Read a file before you change it. Change a file with a short python3 "
    "command that rewrites it, never with sed -i, which differs between systems. After a "
    "change, run what the task asks and check what it prints. When the task is done, say "
    "what you did in one sentence.\n"
)
"""The instructions the page's recipe gives Codex for the shipped model's window."""


def codex_profile(setting: Setting) -> str:
    """Codex's profile, as the page writes it: for the small window its first, with the
    instructions file and the model's own window, and for a model with room its
    second."""
    small = setting.recipe == "small"
    lines = [
        f'model = "{setting.model}"',
        'model_provider = "actio"',
        'web_search = "disabled"',
    ]
    if small:
        lines += [
            'model_instructions_file = "actio-instructions.md"',
            f"model_context_window = {setting.window}",
        ]
    lines += [
        "",
        "[model_providers.actio]",
        'name = "Actio"',
        f'base_url = "{setting.base}/v1"',
        'env_key = "ACTIO_API_KEY"',
        'wire_api = "responses"',
        "",
        "[features]",
        "multi_agent = false",
        "goals = false",
    ]
    return "\n".join(lines) + "\n"


CODEX_UNATTENDED = "plugins = false\n"
"""What Codex's profile is given beyond the page's, as one more line of its last table,
`[features]`, so that a run nobody watches asks the network for nothing but the model.
Every task has a home of its own, and at a start with a new home Codex asks GitHub for
its plugins: `git ls-remote https://github.com/openai/plugins.git HEAD`, and a shallow
fetch of that repository into its home. Seen of Codex 0.174.0 for 8 s beside its task,
and of 0.144.5 by the folder it left; with the line neither asked, and each version's
first request to the gateway had the same tools and messages."""


def codex(setting: Setting) -> Run:
    """Codex: the page's profile with `CODEX_UNATTENDED`, and for the small window its
    instructions file, in the `.codex` folder of the task's home, which `CODEX_HOME`
    names, so that nothing of the person's own configuration or login is read; the key
    in its variable; and its command for print mode."""
    files = {".codex/actio.config.toml": codex_profile(setting) + CODEX_UNATTENDED}
    if setting.recipe == "small":
        files[".codex/actio-instructions.md"] = CODEX_INSTRUCTIONS
    return Run(
        command=(
            "codex",
            "exec",
            "--profile",
            "actio",
            "--sandbox",
            "workspace-write",
            setting.prompt,
        ),
        env={"ACTIO_API_KEY": setting.key, "CODEX_HOME": str(setting.home / ".codex")},
        files=files,
    )


AGENTS = (
    Agent("claude", "Claude Code", claude),
    Agent("aider", "Aider", aider),
    Agent("cn", "Continue", continue_cli),
    Agent("cline", "Cline", cline),
    Agent("codex", "Codex", codex),
)
"""Every agent the recipes page has a recipe for, in the page's order."""
