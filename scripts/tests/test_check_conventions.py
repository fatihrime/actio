"""The instruction files keep most of their longer rules by their opening words, and the
files under conventions/ hold them whole.

`scripts/check_conventions.py` holds the two together. Here it runs on a tree made up
under each test's own folder, the rules of a bakery: the three instruction files, the
API's and the root's with entries and the web app's empty, the files of two of their
folders, and the pages their links lead to. The tree passes as it is written below.
Each other test changes one thing in it, and reads where the check says the faults are,
as `path:line`, and a few words of what it says of one. The last test runs the check
on the repository's own files, so that `make test` holds them too, and not only the
commit hook.
"""

from collections.abc import Mapping
from pathlib import Path

import pytest
from scripts import check_conventions
from scripts.check_conventions import LONGEST, MARKER, WHY, check

ROOT_FILE = "AGENTS.md"
LAYOUT = "conventions/layout.md"
API = "apps/api/AGENTS.md"
WEB = "apps/web/AGENTS.md"
BREAD = "conventions/api/bread.md"
CAKES = "conventions/api/cakes.md"

CANDLE = "a candle is lit last. It waits until the cake is on the table, and nothing holds it."
TREE = {
    ROOT_FILE: """\
# AGENTS.md

Made up for a test. A row that ends by naming `layout.md` after **More in** is whole in [`conventions/layout.md`](conventions/layout.md).

| Path | Purpose |
|---|---|
| `bakery/` | The bakery: [bread](docs/bread.md), rolls … **More in `layout.md`** |
| `shop/` | The shop, whole here |
| `till/` | The till, counted at closing. **More in `layout.md`** |
""",
    LAYOUT: """\
# The layout

The longer rows of the layout in the root [`AGENTS.md`](../AGENTS.md), each whole.

| Path | Purpose |
|---|---|
| `bakery/` | The bakery: [bread](../docs/bread.md), rolls and cakes, each in a folder of its own |
| `till/` | The till, counted at closing. It holds the day's coins |
""",
    API: """\
# AGENTS.md: the bakery

Made up for a test. The root [`AGENTS.md`](../../AGENTS.md) comes first. Most longer rules are whole in a file of [`conventions/api/`](../../conventions/api/), and here by their opening words and that file's name after **More in**.

- **The bakery:**
  - a loaf is weighed before it is sold. **More in `bread.md`**;
  - a roll is baked whole, and stands here whole: no test holds it;
  - a cake is iced once it is cold … **More in `cakes.md`**;
    - a candle is lit last. **More in `cakes.md`**;
  - the dough rests overnight (ADR 0099) … **More in `bread.md`**;
  - the crust is brushed with [milk](../../docs/), never water. **More in `bread.md`**.
""",
    BREAD: """\
# The bakery's conventions: bread

The rules of the bakery about bread, each whole. [`apps/api/AGENTS.md`](../../apps/api/AGENTS.md) has them all, these by their opening words.

- a loaf is weighed before it is sold. The scale is checked each morning, which `test_scale.py` holds;
- the dough rests overnight ([ADR 0099](../../docs/adr/0099-dough.md#rest)) in the cold room, and nothing else rests there;
- the crust is brushed with [milk](../../docs/bread.md), never water. `uv run pytest apps/api/tests/test_brush.py` shows it.
""",
    CAKES: f"""\
# The bakery's conventions: cakes

The rules of the bakery about cakes, each whole: see [the house rules](https://example.com/rules), write to [the baker](mailto:baker@example.com), or go back to [the top](#the-bakerys-conventions-cakes).

| Cake | Its icing |
|---|---|

- a cake is iced once it is cold, and the icing is tasted first: `web/lib/icing.test.ts` holds it;
- {CANDLE}
""",
    "docs/bread.md": "# Bread\n",
    "docs/adr/0099-dough.md": "# 0099: the dough rests\n",
}


def made(root: Path, files: Mapping[str, str | None]) -> Path:
    """A tree under `root` of these files, but those that are None, and of each
    instruction file they leave out, empty: the check reads all three."""
    empty = {instructions.path: "" for instructions in check_conventions.INSTRUCTIONS}
    for path, text in {**empty, **files}.items():
        if text is not None:
            (root / path).parent.mkdir(parents=True, exist_ok=True)
            (root / path).write_text(text)
    return root


def changed(path: str, old: str, new: str, tree: Mapping[str, str] = TREE) -> dict[str, str]:
    """The tree with `old` in one of its files, where it is once, replaced by `new`."""
    assert tree[path].count(old) == 1
    return {**tree, path: tree[path].replace(old, new)}


def line(tree: Mapping[str, str], path: str, piece: str) -> str:
    """Where `piece` is in a file of the tree, on one line alone, as `path:line`."""
    [number] = [
        number for number, text in enumerate(tree[path].splitlines(), start=1) if piece in text
    ]
    return f"{path}:{number}"


def at(faults: list[str]) -> list[str]:
    """Where each fault is, as `path:line`."""
    return [fault.split(": ", 1)[0] for fault in faults]


def test_a_tree_that_keeps_its_rules_as_it_should_passes(tmp_path: Path) -> None:
    assert check(made(tmp_path, TREE)) == []


# --- A line that says **More in ` is an entry --------------------------------------------


@pytest.mark.parametrize(
    "new",
    [
        pytest.param("never water. **More in `bread.md`**. And so on.", id="text-after-its-end"),
        pytest.param("never water. **More in `bread.md`**", id="no-end"),
        pytest.param(
            "never water. **More in `bread.md`**, with tests in `apps/api/tests/test_brush.py`.",
            id="tests-after-the-marker",
        ),
        pytest.param(
            "never water. **More in `../../conventions/api/bread.md`**.", id="a-path-for-a-name"
        ),
        pytest.param("never water. **More in `bread.md`** **More in `bread.md`**.", id="two-files"),
        pytest.param("never water. **More in `bread.md`** |", id="an-item-that-ends-as-a-row"),
    ],
)
def test_a_line_that_says_more_in_and_is_no_entry_fails(tmp_path: Path, new: str) -> None:
    tree = changed(API, "never water. **More in `bread.md`**.", new)

    found = check(made(tmp_path, tree))

    assert at(found) == [line(tree, API, "never water"), line(TREE, BREAD, "the crust")]
    assert "is no entry" in found[0]
    assert "this rule has no entry in apps/api/AGENTS.md" in found[1]


def test_a_line_that_is_neither_an_item_nor_a_row_is_no_entry(tmp_path: Path) -> None:
    tree = changed(API, "  - the crust is brushed", "The crust is brushed")

    found = check(made(tmp_path, tree))

    assert at(found) == [line(tree, API, "never water"), line(TREE, BREAD, "the crust")]
    assert "is no entry" in found[0]


def test_a_row_that_ends_as_a_list_item_is_no_entry(tmp_path: Path) -> None:
    tree = changed(
        ROOT_FILE, "closing. **More in `layout.md`** |", "closing. **More in `layout.md`**;"
    )

    found = check(made(tmp_path, tree))

    assert at(found) == [line(tree, ROOT_FILE, "`till/`"), line(TREE, LAYOUT, "`till/`")]
    assert "is no entry" in found[0]


def test_an_entry_names_a_file_of_its_own_folder(tmp_path: Path) -> None:
    tree = changed(API, "last. **More in `cakes.md`**;", "last. **More in `layout.md`**;")

    found = check(made(tmp_path, tree))

    assert at(found) == [line(tree, API, "a candle"), line(TREE, CAKES, "a candle")]
    assert "names layout.md, which is no file of conventions/api/" in found[0]


# --- Opening words begin exactly one rule -----------------------------------------------


@pytest.mark.parametrize(
    ("path", "old", "new", "rule"),
    [
        pytest.param(
            API,
            "a loaf is weighed before it is sold. **More",
            "a loaf is weighed after it is sold. **More",
            (BREAD, "a loaf"),
            id="an-item",
        ),
        pytest.param(
            ROOT_FILE,
            "The till, counted at closing.",
            "The till, counted at noon.",
            (LAYOUT, "`till/`"),
            id="a-row",
        ),
        pytest.param(
            API,
            "the dough rests overnight (ADR 0099)",
            "the dough rests overnight (ADR 0098)",
            (BREAD, "the dough"),
            id="a-links-words",
        ),
    ],
)
def test_opening_words_that_differ_from_the_rule_by_a_word_fail(
    tmp_path: Path, path: str, old: str, new: str, rule: tuple[str, str]
) -> None:
    tree = changed(path, old, new)

    found = check(made(tmp_path, tree))

    assert at(found) == [line(tree, path, new), line(TREE, *rule)]
    assert f"its opening words begin no rule of {rule[0]}" in found[0]


def test_opening_words_that_begin_two_rules_fail(tmp_path: Path) -> None:
    second = "- a cake is iced once it is cold, and never warm again;\n"
    tree = {**TREE, CAKES: TREE[CAKES] + second}

    found = check(made(tmp_path, tree))

    assert at(found) == [
        line(tree, API, "a cake"),
        line(tree, CAKES, "the icing is tasted"),
        line(tree, CAKES, "never warm again"),
    ]
    assert "its opening words begin 2 rules of conventions/api/cakes.md" in found[0]


@pytest.mark.parametrize(
    ("path", "old", "new"),
    [
        pytest.param(
            API,
            "a candle is lit last. **More",
            f"{CANDLE[:-1]} **More",
            id="an-item-without-its-end",
        ),
        pytest.param(API, "a candle is lit last. **More", f"{CANDLE} **More", id="an-item-whole"),
        pytest.param(
            ROOT_FILE,
            "The till, counted at closing. **More",
            "The till, counted at closing. It holds the day's coins **More",
            id="a-row-without-its-end",
        ),
        pytest.param(
            ROOT_FILE,
            "The till, counted at closing. **More",
            "The till, counted at closing. It holds the day's coins | **More",
            id="a-row-whole",
        ),
        # The rule has a link, which an entry carries without its address.
        pytest.param(
            API,
            "(ADR 0099) … **More",
            "(ADR 0099) in the cold room, and nothing else rests there **More",
            id="a-rule-with-a-link",
        ),
    ],
)
def test_opening_words_that_are_the_whole_rule_fail(
    tmp_path: Path, path: str, old: str, new: str
) -> None:
    tree = changed(path, old, new)

    found = check(made(tmp_path, tree))

    assert at(found) == [line(tree, path, new)]
    assert "its opening words are the whole rule at conventions/" in found[0]


@pytest.mark.parametrize(
    ("new", "said"),
    [
        # The space before the marker is the entry's, not its lead's.
        pytest.param("**More", "is no entry", id="the-marker-right-after-the-lead"),
        pytest.param(" … **More", "has no opening words", id="nothing-before-the-cut"),
    ],
)
def test_an_entry_without_opening_words_fails(tmp_path: Path, new: str, said: str) -> None:
    tree = changed(API, "a candle is lit last. **More", new)

    found = check(made(tmp_path, tree))

    assert at(found) == [line(tree, API, "    - "), line(TREE, CAKES, "a candle")]
    assert said in found[0]


def test_a_backtick_in_opening_words_passes(tmp_path: Path) -> None:
    tree = changed(API, "a candle is lit last. **More", "a candle is lit `last`. **More")
    tree = changed(CAKES, "a candle is lit last.", "a candle is lit `last`.", tree)

    assert check(made(tmp_path, tree)) == []


def test_two_rules_that_begin_alike_told_apart_by_one_word_more_pass(tmp_path: Path) -> None:
    pies = "- a pie is baked in its dish, and served in it;\n- a pie is baked in the oven's top.\n"
    entries = (
        "    - a pie is baked in its … **More in `cakes.md`**;\n"
        "    - a pie is baked in the … **More in `cakes.md`**;\n"
    )
    tree = {**TREE, CAKES: TREE[CAKES] + pies}
    tree = changed(API, "  - the dough rests", entries + "  - the dough rests", tree)

    assert check(made(tmp_path, tree)) == []


# --- Every rule has exactly one entry ---------------------------------------------------


def test_a_rule_without_an_entry_fails(tmp_path: Path) -> None:
    tree = {**TREE, BREAD: TREE[BREAD] + "- a baguette is cut on the bias;\n"}

    found = check(made(tmp_path, tree))

    assert at(found) == [line(tree, BREAD, "a baguette")]
    assert "this rule has no entry in apps/api/AGENTS.md" in found[0]


def test_a_rule_with_two_entries_fails(tmp_path: Path) -> None:
    loaf = "  - a loaf is weighed before it is sold. **More in `bread.md`**;"
    tree = changed(API, loaf, f"{loaf}\n  - a loaf is weighed … **More in `bread.md`**;")
    [first, second] = [
        number for number, text in enumerate(tree[API].splitlines(), start=1) if "a loaf" in text
    ]

    found = check(made(tmp_path, tree))

    assert at(found) == [line(TREE, BREAD, "a loaf")]
    assert f"this rule has 2 entries in apps/api/AGENTS.md, at lines {first}, {second}" in found[0]


def test_the_rules_of_a_file_that_no_entry_names_fail(tmp_path: Path) -> None:
    pies = "# Pies\n\n- a pie is baked in its dish;\n- a pie is cut once it is cool.\n"
    tree = {**TREE, "conventions/api/pies.md": pies}

    found = check(made(tmp_path, tree))

    assert at(found) == ["conventions/api/pies.md:3", "conventions/api/pies.md:4"]


def test_a_file_of_the_folder_with_no_rules_passes(tmp_path: Path) -> None:
    notes = "# Notes\n\nNothing here is a rule yet.\n"

    assert check(made(tmp_path, {**TREE, "conventions/api/notes.md": notes})) == []


def test_a_tables_row_is_a_rule_and_its_header_and_the_line_under_it_are_not(
    tmp_path: Path,
) -> None:
    tree = changed(CAKES, "|---|---|\n", "|---|---|\n| sponge | lemon |\n")

    found = check(made(tmp_path, tree))

    assert at(found) == [line(tree, CAKES, "| sponge |")]
    assert "this rule has no entry" in found[0]


def test_an_entry_on_an_instruction_files_first_line_passes(tmp_path: Path) -> None:
    entries = "\n".join(text for text in TREE[API].splitlines() if MARKER in text)
    assert entries.startswith("  - a loaf")

    assert check(made(tmp_path, {**TREE, API: f"{entries}\n"})) == []


def test_files_without_a_final_newline_pass(tmp_path: Path) -> None:
    tree = {**TREE, **{path: TREE[path].rstrip("\n") for path in (ROOT_FILE, LAYOUT, API, BREAD)}}

    assert check(made(tmp_path, tree)) == []


# --- The entries of a file stand in its rules' order ------------------------------------


def test_two_entries_of_a_file_in_the_other_order_than_their_rules_fail(
    tmp_path: Path,
) -> None:
    dough = "  - the dough rests overnight (ADR 0099) … **More in `bread.md`**;\n"
    crust = (
        "  - the crust is brushed with [milk](../../docs/), never water. **More in `bread.md`**.\n"
    )
    tree = changed(API, dough + crust, crust.replace(".\n", ";\n") + dough.replace(";\n", ".\n"))

    found = check(made(tmp_path, tree))

    assert at(found) == [line(tree, API, "the dough")]
    assert "stands after the entry at line" in found[0]


# --- A part's file is at most 38,000 characters -----------------------------------------


def of_length(length: int) -> str:
    """An instruction file of that many characters, each but its title's of three bytes:
    characters are counted, not bytes."""
    title = "# AGENTS.md\n\n"
    return title + "…" * (length - len(title) - 1) + "\n"


@pytest.mark.parametrize("path", [API, WEB])
def test_a_parts_file_of_38000_characters_passes_and_of_38001_fails(
    tmp_path: Path, path: str
) -> None:
    assert len(of_length(LONGEST)) == LONGEST
    assert check(made(tmp_path / "at", {path: of_length(LONGEST)})) == []

    found = check(made(tmp_path / "over", {path: of_length(LONGEST + 1)}))

    assert at(found) == [f"{path}:3"]
    assert "38,001 characters, and this line goes past the 38,000" in found[0]
    assert "cuts a file it loads by itself at 40,000" in found[0]


def test_the_root_file_may_be_longer(tmp_path: Path) -> None:
    assert check(made(tmp_path, {ROOT_FILE: of_length(2 * LONGEST)})) == []


# --- Every link leads somewhere ---------------------------------------------------------


@pytest.mark.parametrize(
    ("path", "old", "new"),
    [
        pytest.param(
            API, "(../../conventions/api/)", "(../../conventions/apis/)", id="a-parts-file"
        ),
        pytest.param(ROOT_FILE, "(docs/bread.md)", "(docs/bred.md)", id="the-root-file"),
        pytest.param(BREAD, "(../../docs/bread.md)", "(../../docs/milk.md)", id="a-folders-file"),
        pytest.param(
            BREAD,
            "(../../apps/api/AGENTS.md)",
            "(../../apps/api/AGENT.md)",
            id="backticked-words-in-a-folders-file",
        ),
        pytest.param(
            BREAD,
            "(../../docs/adr/0099-dough.md#rest)",
            "(../../docs/adr/0098-dough.md#rest)",
            id="with-a-fragment",
        ),
        pytest.param(LAYOUT, "(../docs/bread.md)", "(docs/bread.md)", id="the-roots-folder"),
    ],
)
def test_a_link_that_leads_nowhere_fails(tmp_path: Path, path: str, old: str, new: str) -> None:
    tree = changed(path, old, new)

    found = check(made(tmp_path, tree))

    assert at(found) == [line(tree, path, new)]
    assert f"the link to {new[1:-1]} leads nowhere" in found[0]


@pytest.mark.parametrize(
    ("path", "old", "new"),
    [
        pytest.param(
            API,
            "Made up for a test.",
            "Made up for a test. A relative link such as `[the docs](docs/x.md)` is shown as written.",
            id="a-parts-file",
        ),
        pytest.param(
            BREAD,
            "each whole.",
            "each whole. A link reads `[words](address)`, as `[the till](../till.md)` does.",
            id="a-folders-file",
        ),
        pytest.param(
            ROOT_FILE,
            "Made up for a test.",
            "Made up for a test. Write ``[a `b`](c.md)`` with two backticks around it.",
            id="a-span-of-two-backticks",
        ),
    ],
)
def test_link_shaped_text_in_a_code_span_is_no_link(
    tmp_path: Path, path: str, old: str, new: str
) -> None:
    assert check(made(tmp_path, changed(path, old, new))) == []


def test_a_link_beside_a_code_span_is_still_a_link(tmp_path: Path) -> None:
    tree = changed(
        API,
        "Made up for a test.",
        "Made up for a test. `[the docs](docs/x.md)` is shown as written, [`the shop`](shop.md) is a link.",
    )

    found = check(made(tmp_path, tree))

    assert at(found) == [line(tree, API, "the shop")]
    assert "the link to shop.md leads nowhere" in found[0]


def test_link_shaped_lines_in_a_fenced_block_are_no_links(tmp_path: Path) -> None:
    fenced = "\n```markdown\n[the docs](nowhere.md)\n```\n\nSee [the pies](pies.md).\n"
    tree = {**TREE, CAKES: TREE[CAKES] + fenced}

    found = check(made(tmp_path, tree))

    assert at(found) == [line(tree, CAKES, "the pies")]


# --- What the check prints, and the repository ------------------------------------------


def test_an_instruction_file_that_isnt_there_is_a_fault_and_the_others_are_checked(
    tmp_path: Path,
) -> None:
    web = "# AGENTS.md: the shop\n\nSee [the shop](shop.md).\n"

    found = check(made(tmp_path, {**TREE, API: None, WEB: web}))

    assert at(found) == [f"{API}:1", f"{WEB}:3"]
    assert "the file isn't there" in found[0]


def test_the_check_says_each_fault_then_where_the_layout_is_described(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    tree = {**TREE, BREAD: TREE[BREAD] + "- a baguette is cut on the bias;\n"}
    monkeypatch.setattr(check_conventions, "ROOT", made(tmp_path, tree))

    with pytest.raises(SystemExit) as exit_:
        check_conventions.main()

    assert str(exit_.value).splitlines() == [
        f"{line(tree, BREAD, 'a baguette')}: this rule has no entry in apps/api/AGENTS.md: "
        '"a baguette is cut on the bias;"',
        WHY,
    ]


def test_the_repositorys_own_files_pass() -> None:
    assert check(check_conventions.ROOT) == []
