"""Fails when an instruction file and the files that hold its longer rules disagree.

Three instruction files say how to work here: `AGENTS.md` at the root, and the
conventions of the API and of the web app, `apps/api/AGENTS.md` and `apps/web/AGENTS.md`.
Each has a folder whose files hold most of its longer rules whole, a file for each
subject: conventions/ for the root, conventions/api/ and conventions/web/ for the other
two. In such a file a rule is one line, a list item that begins with `- `, or a table's
row but its header and the line under it. The instruction file keeps the rule as one
line too, an entry, of exactly this shape:

    - the rule's opening words … **More in `NAME.md`**;

that is, a list item's indentation and `- `, or nothing before a table's row; the
opening words, with ` …` after them when they stop in the middle of a sentence; the file
of the folder that holds the rule; and `;` or `.`, or ` |` for a row, at its end. A
session reads an instruction file whole and the other files only for what it works on:
all it knows of a rule it doesn't open is its entry. So this holds, for each instruction
file and its folder:

- a line that says **More in ` is an entry, and the file it names is in the folder;
- an entry's opening words begin exactly one rule of that file, and are not all of it,
  with its end or without, with each link's address taken out of both sides: an entry
  carries none, to stay short;
- every rule of the folder's files has exactly one entry;
- the entries of one file stand in the order of its rules, which "above" and "below" in
  a rule go by;
- the API's and the web app's files are at most 38,000 characters: Claude Code cuts a
  file it loads by itself at 40,000, on a model with a window of 200K;
- every link of these files to a file leads to a file or a folder that exists. What a
  code span or a fenced block of code holds is no link.

Usage: check_conventions.py, from anywhere. pre-commit runs it when Markdown changes.
"""

import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path
from typing import NamedTuple

ROOT = Path(__file__).resolve().parent.parent


@dataclass(frozen=True)
class Instructions:
    """An instruction file, the folder whose `.md` files hold its longer rules whole, and
    whether it is held to LONGEST. Both paths are from the repository's root."""

    path: str
    folder: str
    limited: bool


INSTRUCTIONS = (
    Instructions("AGENTS.md", "conventions", limited=False),
    Instructions("apps/api/AGENTS.md", "conventions/api", limited=True),
    Instructions("apps/web/AGENTS.md", "conventions/web", limited=True),
)
# Claude Code cuts a file it loads by itself at CUT characters, on a model with a window
# of 200K. LONGEST leaves a margin under it.
LONGEST = 38_000
CUT = 40_000

MARKER = "**More in `"
ENTRY = re.compile(
    # A list item's indentation and `- `, or nothing before a table's row.
    r"(?:(?P<item> *- )|(?=\| ))"
    r"(?P<words>.*?)(?: …)? \*\*More in `(?P<name>[^`/]+\.md)`\*\*"
    # A list item ends with `;` or `.`, a row with ` |`.
    r"(?(item)[;.]| \|)"
)
LINK = re.compile(r"\[([^\]\[]+)\]\((?!\s)([^)\s]+)\)")
SCHEME = re.compile(r"[A-Za-z][A-Za-z0-9+.-]*:")
# A code span, on one line: a run of backticks, what it holds, and a run as long.
CODE = re.compile(r"(?<!`)(`+)(?!`)(.+?)(?<!`)\1(?!`)")
FENCE = re.compile(r" *(?P<marks>`{3,}|~{3,})")

SHAPE = (
    "says **More in ` but is no entry, which reads <opening words>[ …] **More in `NAME.md`** "
    'and ends with ";" or ".", or " |" in a table\'s row, with nothing after it'
)
WHY = (
    "An instruction file keeps a longer rule by its opening words and names the file "
    'under conventions/ that holds it whole: see "Conventions" in AGENTS.md.'
)


class Rule(NamedTuple):
    """A rule of a folder's file: its line, its text, and its text without its end, the
    `;` or `.` of a list item or the ` |` of a row, which an entry leaves out."""

    line: int
    text: str
    bare: str


def quoted(text: str) -> str:
    """The first 60 characters of a line, enough to find it by."""
    return f'"{text[:60]}…"' if len(text) > 60 else f'"{text}"'


def unlinked(text: str) -> str:
    """The text with each link's address taken out: `[words](address)` is `words`."""
    return LINK.sub(r"\1", text)


def rules(text: str) -> Iterator[Rule]:
    """The rules of a folder's file: each list item from after its `- `, and each row of
    a table but its header and the line under it, whole."""
    row = 0  # which line of a table this one is, from 1, or 0 outside one
    for number, line in enumerate(text.splitlines(), start=1):
        row = row + 1 if line.startswith("|") else 0
        if row > 2:
            yield Rule(number, line, line.removesuffix(" |"))
        elif line.startswith("- "):
            item = line[2:]
            yield Rule(number, item, item[:-1] if item.endswith((";", ".")) else item)


def as_prose(text: str) -> str:
    """The text with what code holds blanked out, place for place: the lines of a fenced
    block, and what a code span holds between its backticks. A link whose words are a
    code span is still a link."""
    lines = []
    opened = ""  # the marks that opened the fenced block this line is in
    for line in text.split("\n"):
        fence = FENCE.match(line)
        if opened:
            if fence and fence["marks"].startswith(opened) and line.strip() == fence["marks"]:
                opened = ""
            lines.append(" " * len(line))
        elif fence:
            opened = fence["marks"]
            lines.append(" " * len(line))
        else:
            lines.append(CODE.sub(lambda span: span[1] + " " * len(span[2]) + span[1], line))
    return "\n".join(lines)


def dead_links(shown: str, text: str, base: Path) -> Iterator[str]:
    """The links of a file that lead to no file or folder, read from `base`, its folder."""
    prose = as_prose(text)
    for link in LINK.finditer(prose):
        address = link[2]
        if address.startswith("#") or SCHEME.match(address):
            continue
        if not (base / address.partition("#")[0]).exists():
            number = prose.count("\n", 0, link.start()) + 1
            yield f"{shown}:{number}: the link to {address} leads nowhere: nothing is there"


def faults(root: Path, instructions: Instructions) -> Iterator[str]:
    """What is wrong in one instruction file and the files of its folder, under `root`,
    each as `path:line: what is wrong`."""
    own, folder = instructions.path, instructions.folder
    if not (root / own).is_file():
        yield f"{own}:1: the file isn't there, so nothing of {folder}/ is held to it"
        return
    text = (root / own).read_text()
    files = {file.name: file.read_text() for file in sorted((root / folder).glob("*.md"))}
    rules_of = {name: list(rules(each)) for name, each in files.items()}
    # The lines of the entries each rule has, by the rule's file and line.
    entered: dict[tuple[str, int], list[int]] = {
        (name, rule.line): [] for name, its in rules_of.items() for rule in its
    }
    # For each file, the line of the last entry that named it, and of that entry's rule.
    last: dict[str, tuple[int, int]] = {}

    for number, line in enumerate(text.splitlines(), start=1):
        if MARKER not in line:
            continue
        where = f"{own}:{number}:"
        entry = ENTRY.fullmatch(line)
        if entry is None or line.count(MARKER) > 1:
            yield f"{where} {SHAPE}: {quoted(line.lstrip())}"
            continue
        words, name = unlinked(entry["words"]), entry["name"]
        shown = quoted(line[len(entry["item"] or "") :])
        if name not in files:
            yield f"{where} names {name}, which is no file of {folder}/: {shown}"
            continue
        if not words:
            yield f"{where} has no opening words before **More in: {shown}"
            continue
        begun = [rule for rule in rules_of[name] if unlinked(rule.text).startswith(words)]
        if not begun:
            yield f"{where} its opening words begin no rule of {folder}/{name}: {shown}"
            continue
        if len(begun) > 1:
            yield (
                f"{where} its opening words begin {len(begun)} rules of {folder}/{name}, "
                f"at lines {', '.join(str(rule.line) for rule in begun)}: {shown}"
            )
            continue
        [rule] = begun
        entered[name, rule.line].append(number)
        if words in (unlinked(rule.text), unlinked(rule.bare)):
            yield (
                f"{where} its opening words are the whole rule at {folder}/{name}:{rule.line}, "
                f"where they should be its beginning: {shown}"
            )
        if name in last and rule.line < last[name][1]:
            before, later = last[name]
            yield (
                f"{where} stands after the entry at line {before}, whose rule comes later "
                f"in {folder}/{name} (line {later}, this one's {rule.line}): the entries of a "
                f"file stand in the order of its rules: {shown}"
            )
        last[name] = (number, rule.line)

    for name, its in rules_of.items():
        for rule in its:
            entries = entered[name, rule.line]
            where = f"{folder}/{name}:{rule.line}:"
            if not entries:
                yield f"{where} this rule has no entry in {own}: {quoted(rule.text)}"
            elif len(entries) > 1:
                yield (
                    f"{where} this rule has {len(entries)} entries in {own}, at lines "
                    f"{', '.join(map(str, entries))}: {quoted(rule.text)}"
                )

    if instructions.limited and len(text) > LONGEST:
        number = text.count("\n", 0, LONGEST) + 1
        yield (
            f"{own}:{number}: the file is {len(text):,} characters, and this line goes past "
            f"the {LONGEST:,} it may have: Claude Code cuts a file it loads by itself at "
            f"{CUT:,} on a model with a window of 200K. Move a rule to a file under "
            f"{folder}/, or shorten opening words"
        )

    yield from dead_links(own, text, (root / own).parent)
    for name, each in files.items():
        yield from dead_links(f"{folder}/{name}", each, root / folder)


def check(root: Path) -> list[str]:
    """Every fault of the three instruction files and their folders under `root`."""
    return [fault for instructions in INSTRUCTIONS for fault in faults(root, instructions)]


def main() -> None:
    found = check(ROOT)
    if found:
        sys.exit("\n".join([*found, WHY]))


if __name__ == "__main__":
    main()
