"""Deals the Python tests' files to several parts, which CI runs side by side.

    test_parts.py 2/4

prints the files of the second part of four, a path a line, from the repository's root:
what `make test-part part=2/4` hands to pytest, and each of CI's jobs a part of its own
(ADR 0089). The parts hold between them, each once, every `test_*.py` under the
`testpaths` of pyproject.toml, but those of the quota engine: they run on their own, with
the gate on the engine's coverage (`make test-quota`).

A file's size says little of the time it takes, so the files are dealt by the seconds
each took, which test_seconds.json holds, beside this script: the longest first, each to
the part that is the shortest so far. `ACTIO_RECORD_TEST_SECONDS=1 make test` writes
that table anew (see conftest.py at the root). A file it doesn't know is taken to last as
long as the median of those it knows, and an entry whose file is gone is passed over: a
table that is out of date makes the parts uneven, and leaves no test out.

It ends with status 2, one line on standard error and nothing on standard output for
anything that names no part, and for more parts than there are files: pytest given no
files would run them all.

Usage: test_parts.py K/N, from anywhere.
"""

import json
import re
import statistics
import sys
import tomllib
from collections.abc import Mapping, Sequence
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SECONDS = ROOT / "scripts" / "test_seconds.json"
# The folder of `testpaths` whose tests run on their own, with their gate.
QUOTA = "packages/quota/tests"

PART = re.compile(r"([0-9]+)/([0-9]+)")


def files_to_deal(root: Path) -> list[str]:
    """Every test file under pytest's `testpaths` but the quota engine's, by its path
    from `root`."""
    settings = tomllib.loads((root / "pyproject.toml").read_text())
    folders = [folder for folder in settings["tool"]["pytest"]["testpaths"] if folder != QUOTA]
    return sorted(
        path.relative_to(root).as_posix()
        for folder in folders
        for path in (root / folder).rglob("test_*.py")
    )


def deal(files: Sequence[str], seconds: Mapping[str, float], parts: int) -> list[list[str]]:
    """The files in `parts` parts, each part in the order of its paths.

    Of two files that take as long, the first by its path is dealt first, and of two
    parts as short, the one with fewer files takes the next. So no part is empty while
    there are as many files as parts, though a file may be recorded as taking no time.
    """
    known = {file: seconds[file] for file in files if file in seconds}
    unknown = statistics.median(known.values()) if known else 1.0
    took = {file: known.get(file, unknown) for file in files}

    dealt: list[list[str]] = [[] for _ in range(parts)]
    lasts = [0.0] * parts
    for file in sorted(files, key=lambda file: (-took[file], file)):
        shortest = min(range(parts), key=lambda part: (lasts[part], len(dealt[part])))
        dealt[shortest].append(file)
        lasts[shortest] += took[file]
    return [sorted(part) for part in dealt]


def refused(why: str) -> int:
    sys.stderr.write(f"test_parts.py: {why}\n")
    return 2


def main(arguments: list[str]) -> int:
    asked = PART.fullmatch(arguments[0]) if len(arguments) == 1 else None
    if asked is None:
        return refused("name one part as K/N, such as 2/4, the second of four")
    part, parts = int(asked[1]), int(asked[2])
    if not 1 <= part <= parts:
        return refused(f"there is no part {part} of {parts}: K is 1 to N in K/N")
    files = files_to_deal(ROOT)
    if parts > len(files):
        return refused(f"there are {len(files)} files, too few for {parts} parts")
    dealt = deal(files, json.loads(SECONDS.read_text()), parts)
    sys.stdout.write("".join(f"{file}\n" for file in dealt[part - 1]))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
