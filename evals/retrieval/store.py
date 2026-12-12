"""The recorded vectors of the model that embeds: each text's vector, kept in the
repository, so that the eval is scored without the model that made them (ADR 0065).

A store is a folder, `vectors/<model>/`, or for a run compared `vectors-compared/<name>/`
(`evals.retrieval.compared`), of two kinds of file:

- `index.json`: what made the vectors and when, `About`: the model, its provider, the
  vectors' length, the day they were recorded, the note of the run that recorded them,
  and what the model was sent before a question's text and before a passage's;
- the vectors, each kept as its text's SHA-256 digest, 32 bytes, then its numbers as
  little-endian float32, what Postgres keeps of a passage's vector, as many as the model
  gave: a shorter vector is padded where it is searched, never here. The records are
  sorted by digest, and each file holds those whose digests' hexadecimal begins with its
  name, `0.bin` to `f.bin`: by as many of the digest's first hexadecimal digits as keep
  every file at `FILE_AT_MOST` bytes at the most.

So the same texts write the same bytes, whatever order they were asked in, and a text
added changes one file, until a file would pass the bound: then the files are named by
a digit more, and all of them change. Nothing but the standard library reads or writes
them.
"""

import hashlib
import json
import struct
from collections.abc import Mapping, Sequence
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

INDEX = "index.json"
SUFFIX = ".bin"
KEY_LENGTH = 32
"""The bytes of a text's SHA-256 digest, which a record begins with."""
FILE_AT_MOST = 400_000
"""The most bytes a file of vectors holds: below the 500 kB the commit hook refuses."""


class StoreError(Exception):
    """A store that can't be read or written: one line that says which, and why."""


@dataclass(frozen=True, slots=True)
class About:
    """What a store's index says: the model that made the vectors, by its name on its
    server, the provider it was asked on, by its name in the models file, the vectors'
    length, the day they were recorded, as `YYYY-MM-DD` in UTC, what the run that
    recorded them noted of the machine, if anything, and what the model was sent before
    each text a question is searched with and before what is embedded of each passage,
    `""` for nothing. A vector is kept under its text without the prefix."""

    model: str
    provider: str
    length: int
    recorded: str
    note: str | None
    question_prefix: str
    passage_prefix: str


@dataclass(frozen=True, slots=True)
class Store:
    """A store as it was read: its index, and each vector by its text's digest."""

    about: About
    vectors: Mapping[bytes, tuple[float, ...]]

    def vector_of(self, text: str) -> tuple[float, ...] | None:
        """The vector recorded for `text`, or `None`."""
        return self.vectors.get(key_of(text))


def key_of(text: str) -> bytes:
    """A text's key: the SHA-256 digest of its UTF-8 bytes."""
    return hashlib.sha256(text.encode()).digest()


def files_of(vectors: Mapping[bytes, Sequence[float]], length: int) -> dict[str, bytes]:
    """The files that keep `vectors`, each of `length` numbers, by their names: as few of
    the digests' first hexadecimal digits as keep each file at `FILE_AT_MOST` bytes."""
    record = KEY_LENGTH + 4 * length
    packing = struct.Struct(f"<{length}f")
    keys = sorted(vectors)
    for digits in range(1, 2 * KEY_LENGTH + 1):
        groups: dict[str, list[bytes]] = {}
        for key in keys:
            groups.setdefault(key.hex()[:digits], []).append(key)
        if all(len(group) * record <= FILE_AT_MOST for group in groups.values()):
            return {
                f"{prefix}{SUFFIX}": b"".join(key + packing.pack(*vectors[key]) for key in group)
                for prefix, group in groups.items()
            }
    raise StoreError(f"a vector of {length} numbers is larger than a file may be")


def write(folder: Path, about: About, vectors: Mapping[bytes, Sequence[float]]) -> int:
    """Writes the store anew into `folder`: its index and its files of vectors, and takes
    away the files of vectors that were there and are no longer among them, so that it
    holds `vectors` and nothing else. Every vector must have `about.length` numbers.
    Returns how many files of vectors it wrote."""
    wrong = next((len(vector) for vector in vectors.values() if len(vector) != about.length), None)
    if wrong is not None:
        raise StoreError(f"a vector of {wrong} numbers can't be kept among those of {about.length}")
    files = files_of(vectors, about.length)
    folder.mkdir(parents=True, exist_ok=True)
    for old in folder.glob(f"*{SUFFIX}"):
        if old.name not in files:
            old.unlink()
    for name, content in files.items():
        (folder / name).write_bytes(content)
    (folder / INDEX).write_text(
        json.dumps(asdict(about), indent=2, sort_keys=True, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return len(files)


def read(folder: Path) -> Store:
    """The store in `folder`, or the failure its one line is: one without its index,
    a file that isn't a whole number of records, a record in a file its digest doesn't
    name, or a text twice."""
    index = folder / INDEX
    if not index.is_file():
        raise StoreError(f"{folder} holds no recorded vectors: it has no {INDEX}")
    about = _about(index)
    record = KEY_LENGTH + 4 * about.length
    packing = struct.Struct(f"<{about.length}f")
    vectors: dict[bytes, tuple[float, ...]] = {}
    for path in sorted(folder.glob(f"*{SUFFIX}")):
        content = path.read_bytes()
        if len(content) % record:
            raise StoreError(f"{path.name} isn't a whole number of vectors of {about.length}")
        for start in range(0, len(content), record):
            key = content[start : start + KEY_LENGTH]
            if not key.hex().startswith(path.stem):
                raise StoreError(f"{path.name} holds a vector its name doesn't")
            if key in vectors:
                raise StoreError(f"{path.name} holds a text's vector that is kept already")
            vectors[key] = packing.unpack_from(content, start + KEY_LENGTH)
    return Store(about, vectors)


def _about(index: Path) -> About:
    """A store's index, as it was written, or the failure its one line is."""
    try:
        said: Any = json.loads(index.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise StoreError(f"{index} can't be read: {error}") from None
    match said:
        case {
            "model": str() as model,
            "provider": str() as provider,
            "length": int() as length,
            "recorded": str() as recorded,
            "note": str() | None as note,
            "question_prefix": str() as question_prefix,
            "passage_prefix": str() as passage_prefix,
        } if len(said) == 7 and length >= 1:
            return About(model, provider, length, recorded, note, question_prefix, passage_prefix)
    raise StoreError(f"{index} isn't a store's index")
