"""The eval runs each agent by its recipe on `docs/guides/coding-agents.md`, and only
adds what a run nobody watches needs.

The page's code blocks are read here, each under its agent's heading, and each recipe is
held to them: byte for byte where it is a file (Codex's two profiles, each with the one
line the eval adds after it, and its instructions, Continue's file), and word for word
where it is a command or a variable,
each command split as a shell splits it, with the page's prompt, model and file in their
places. The page's lines use the shipped model, `standard`, its window of 8,192 tokens,
the stack at `http://localhost:8080` and `act_…` for the key; Codex's second profile and
Claude Code's whole recipe are the cloud example's, `gemini-lite`. What the eval adds is
named here, and nothing else may differ: a change to the page that the eval doesn't
follow, or the other way round, fails a test.
"""

import re
import shlex
import tomllib
from dataclasses import dataclass
from pathlib import Path

from evals.agents import recipes, runner
from evals.agents.recipes import Recipe, Run, Setting

PAGE = Path(__file__).resolve().parents[3] / "docs" / "guides" / "coding-agents.md"
BASE = "http://localhost:8080"
KEY = "act_…"
HOME = Path("~")
FENCE = re.compile(r"^(?P<indent> *)```(?P<language>\w*)\s*$")


@dataclass(frozen=True)
class Block:
    language: str
    indent: int
    text: str


def sections() -> dict[str, list[Block]]:
    """The page's code blocks, under the `## ` heading each stands under."""
    found: dict[str, list[Block]] = {}
    heading = ""
    lines = PAGE.read_text().splitlines()
    at = 0
    while at < len(lines):
        line = lines[at]
        opened = FENCE.match(line)
        if line.startswith("## "):
            heading = line[3:].strip()
            found[heading] = []
        elif opened:
            indent = len(opened["indent"])
            body = []
            at += 1
            while not lines[at].startswith(" " * indent + "```"):
                body.append(lines[at][indent:])
                at += 1
            found.setdefault(heading, []).append(
                Block(opened["language"], indent, "\n".join(body) + "\n")
            )
        at += 1
    return found


SECTIONS = sections()


def lines_of(agent: str, language: str = "sh") -> list[str]:
    """Every line of the agent's blocks of a language."""
    return [
        line
        for block in SECTIONS[agent]
        if block.language == language
        for line in block.text.splitlines()
    ]


def command(agent: str, begins: str) -> list[str]:
    """The first command of the agent's blocks that begins so, split as a shell splits
    it."""
    found = [line for line in lines_of(agent) if line.startswith(begins)]
    assert found, f"no command of {agent} begins with {begins!r}"
    return shlex.split(found[0])


def exported(agent: str, begins: str = "") -> dict[str, str]:
    """The variables the first of the agent's blocks that exports any exports, as a
    shell reads them, or of the first that holds a line that begins with `begins`."""
    for block in SECTIONS[agent]:
        lines = block.text.splitlines()
        if block.language != "sh" or not any(line.startswith("export ") for line in lines):
            continue
        if begins and not any(line.startswith(begins) for line in lines):
            continue
        return dict(
            shlex.split(line)[1].partition("=")[::2] for line in lines if line.startswith("export ")
        )
    raise AssertionError(f"no block of {agent} exports a variable")


def run_of(
    agent: str,
    *,
    prompt: str,
    model: str = "standard",
    window: int = 8192,
    recipe: Recipe = "small",
    files: tuple[str, ...] = (),
) -> Run:
    found = {each.name: each for each in recipes.AGENTS}[agent]
    return found.recipe(
        Setting(
            base=BASE,
            key=KEY,
            model=model,
            window=window,
            recipe=recipe,
            prompt=prompt,
            files=files,
            home=HOME,
        )
    )


def after(words: list[str], flag: str) -> str:
    return words[words.index(flag) + 1]


def test_the_agents_are_the_pages_in_its_order() -> None:
    headings = [heading for heading in SECTIONS if heading]
    assert headings == [agent.title for agent in recipes.AGENTS]
    assert [agent.name for agent in recipes.AGENTS] == ["claude", "aider", "cn", "cline", "codex"]


def test_claude_code_small() -> None:
    page = command("Claude Code", "claude --bare -p ")
    run = run_of("claude", prompt=after(page, "-p"))
    assert list(run.command) == page
    assert dict(run.env) == {
        **exported("Claude Code"),
        "CLAUDE_CONFIG_DIR": str(HOME / ".claude"),
    }
    assert run.files == {}
    assert run.before == ()


def test_claude_code_whole() -> None:
    page = command("Claude Code", "claude -p ")
    # The cloud example's block sets the model again, to the one with room.
    assert exported("Claude Code", "claude -p ") == {"ANTHROPIC_MODEL": "gemini-lite"}
    run = run_of("claude", prompt=after(page, "-p"), model="gemini-lite", recipe="whole")
    assert list(run.command) == page
    assert dict(run.env) == {
        **exported("Claude Code"),
        "ANTHROPIC_MODEL": "gemini-lite",
        "CLAUDE_CONFIG_DIR": str(HOME / ".claude"),
    }


def test_claude_codes_variables_are_the_five_of_the_page() -> None:
    assert exported("Claude Code") == {
        "ANTHROPIC_BASE_URL": BASE,
        "ANTHROPIC_AUTH_TOKEN": KEY,
        "ANTHROPIC_MODEL": "standard",
        "CLAUDE_CODE_DISABLE_EXPERIMENTAL_BETAS": "1",
        "CLAUDE_CODE_DISABLE_NONESSENTIAL_TRAFFIC": "1",
    }


def test_aider_is_the_page_and_three_switches() -> None:
    page = command("Aider", "aider --model openai/standard --no-show-model-warnings --yes-always")
    files = (page[-1],)
    for recipe in ("small", "whole"):
        run = run_of("aider", prompt=after(page, "--message"), recipe=recipe, files=files)
        unattended = ["--no-analytics", "--no-check-update", "--no-show-release-notes"]
        assert [word for word in run.command if word in unattended] == unattended
        assert [word for word in run.command if word not in unattended] == page
        assert dict(run.env) == exported("Aider")
        assert run.files == {}
        assert run.before == ()


def test_aiders_three_switches_are_named_once() -> None:
    assert recipes.AIDER_UNATTENDED == (
        "--no-analytics",
        "--no-check-update",
        "--no-show-release-notes",
    )


def test_continue() -> None:
    page = command("Continue", "cn --config ~/actio.yaml -p ")
    [file] = [block.text for block in SECTIONS["Continue"] if block.language == "yaml"]
    for recipe in ("small", "whole"):
        run = run_of("cn", prompt=after(page, "-p"), recipe=recipe)
        assert list(run.command) == page
        assert dict(run.files) == {"actio.yaml": file}
        assert dict(run.env) == exported("Continue")
        assert run.before == ()


def test_cline() -> None:
    auth = command("Cline", "cline auth ")
    page = command("Cline", 'cline "')
    for recipe in ("small", "whole"):
        run = run_of("cline", prompt=page[1], recipe=recipe)
        assert list(run.command) == page
        assert [list(each) for each in run.before] == [auth]
        assert run.env == {}
        assert run.files == {}


def test_codex_small() -> None:
    page = command("Codex", "codex exec --profile actio --sandbox workspace-write ")
    profiles = [
        block.text for block in SECTIONS["Codex"] if block.language == "toml" and block.indent == 0
    ]
    [instructions] = [block.text for block in SECTIONS["Codex"] if block.language == "text"]
    run = run_of("codex", prompt=page[-1])
    assert list(run.command) == page
    assert dict(run.files) == {
        ".codex/actio.config.toml": profiles[0] + "plugins = false\n",
        ".codex/actio-instructions.md": instructions,
    }
    assert dict(run.env) == exported("Codex") | {"CODEX_HOME": str(HOME / ".codex")}
    assert run.before == ()


def test_codex_whole() -> None:
    page = command("Codex", "codex exec --profile actio --sandbox workspace-write ")
    profiles = [
        block.text for block in SECTIONS["Codex"] if block.language == "toml" and block.indent == 0
    ]
    run = run_of("codex", prompt=page[-1], model="gemini-lite", window=1_048_576, recipe="whole")
    assert list(run.command) == page
    assert dict(run.files) == {".codex/actio.config.toml": profiles[-1] + "plugins = false\n"}
    assert dict(run.env) == exported("Codex") | {"CODEX_HOME": str(HOME / ".codex")}


def test_codexs_one_line_is_named_once() -> None:
    assert recipes.CODEX_UNATTENDED == "plugins = false\n"


def test_codexs_one_line_turns_its_plugins_off_and_changes_nothing_else() -> None:
    """The line is the last of the file, so it belongs to whichever table the page's
    profile ends with: read as Codex reads the file, it must be `[features]`'s."""
    profiles = [
        block.text for block in SECTIONS["Codex"] if block.language == "toml" and block.indent == 0
    ]
    cases: list[tuple[Recipe, str, int, str]] = [
        ("small", "standard", 8192, profiles[0]),
        ("whole", "gemini-lite", 1_048_576, profiles[-1]),
    ]
    for recipe, model, window, profile in cases:
        run = run_of("codex", prompt="", model=model, window=window, recipe=recipe)
        page = tomllib.loads(profile)
        assert "plugins" not in page["features"]
        page["features"]["plugins"] = False
        assert tomllib.loads(run.files[".codex/actio.config.toml"]) == page


def test_codex_small_has_the_models_own_window() -> None:
    run = run_of("codex", prompt="", window=4096)
    assert "\nmodel_context_window = 4096\n" in run.files[".codex/actio.config.toml"]


def test_the_recipes_by_the_window() -> None:
    assert runner.recipe_for(8192) == "small"
    assert runner.recipe_for(32_767) == "small"
    assert runner.recipe_for(32_768) == "whole"
    assert runner.recipe_for(1_048_576) == "whole"
