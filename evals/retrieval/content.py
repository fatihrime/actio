"""What the eval asks about: the knowledge base, read by the product's own reader, and the
questions, each with the section that answers it in each language.

**The knowledge base** is a folder of languages, `kb/velora/<language>/`, each a folder of
documents, read as the product reads an upload (`read_knowledge`): every file whose name
doesn't begin with a dot, in sorted order, its kind told by its bytes alone
(`actio.knowledge.documents.kind_of`), which must be `text`, and its passages as
`actio.knowledge.reading.read` cuts them, in a child process of its own, a Markdown file's
ATX headings its headings. A document is named by its path, `<language>/<file name>`.

**The questions** are `questions.toml` (`read_questions`), an entry a question:

```toml
[[question]]
id = "lumo-in-green"
kind = "clear"
en.asked = "Is the Lumo sold in a green colour?"
en.document = "en/1-models.md"
en.heading = "Velora Cycles: the models > Lumo, the city bike > Price and colours"
tr.asked = "Lumo'nun yeşil rengi var mı?"
tr.document = "tr/1-modeller.md"
tr.heading = "Velora Cycles: modeller > Lumo, şehir bisikleti > Fiyat ve renkler"
```

`kind` is one of `KINDS`; a follow-up has the questions before it in each language,
oldest first, as a conversation reads (`en.before = ["…", "…"]`), and the section that
answers it is the passage's heading path, exactly, in the document named.
"""

import asyncio
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal, cast

from actio.knowledge import documents, reading

type Kind = Literal["clear", "exact", "follow-up"]
KINDS: tuple[Kind, ...] = ("clear", "exact", "follow-up")
"""A question's kinds: `clear` names what it asks about; `exact` has a code, as the
knowledge base writes it, for its only handle; `follow-up` names its subject in none of
its words, but in the questions before it."""

type Section = tuple[str, str]
"""A section of the knowledge base: a document's path and a heading's path, as its
passages have it."""


class ContentError(Exception):
    """The knowledge base or the questions, wrong: one line that says where, and why."""


@dataclass(frozen=True, slots=True)
class Document:
    """A document of the knowledge base, as the product read it: its language, its path,
    `<language>/<file name>`, the file's name, which it is uploaded with, how many bytes
    it is, and its passages, in its order."""

    language: str
    path: str
    name: str
    size: int
    passages: tuple[reading.Passage, ...]


@dataclass(frozen=True, slots=True)
class Asked:
    """A question in one language: its words, the questions before it, oldest first, and
    the section that answers it."""

    text: str
    before: tuple[str, ...]
    gold: Section


@dataclass(frozen=True, slots=True)
class Question:
    """An entry of the questions: its id, its kind, and the question in each language."""

    id: str
    kind: Kind
    asked: Mapping[str, Asked]

    @property
    def gold(self) -> frozenset[Section]:
        """The sections that answer it, one in each language: a passage of any of them is
        right."""
        return frozenset(asked.gold for asked in self.asked.values())


def read_knowledge(folder: Path) -> list[Document]:
    """The documents of the knowledge base in `folder`, language by language, each in
    the order of its files' names, their readings all at once."""
    if not folder.is_dir():
        raise ContentError(f"there is no knowledge base at {folder}")
    languages = sorted(path for path in folder.iterdir() if path.is_dir())
    files = [
        (language.name, path.name, path.read_bytes())
        for language in languages
        for path in sorted(language.iterdir())
        if path.is_file() and not path.name.startswith(".")
    ]
    if not files:
        raise ContentError(f"the knowledge base at {folder} holds no document")
    return asyncio.run(_read_all(files))


async def _read_all(files: Sequence[tuple[str, str, bytes]]) -> list[Document]:
    """The documents of `files`, each its language, its name and its bytes, in their
    order."""
    return list(await asyncio.gather(*(_read(*file) for file in files)))


async def _read(language: str, name: str, content: bytes) -> Document:
    """One document, as the product reads an upload: told by its bytes, read and cut."""
    named = f"{language}/{name}"
    kind = documents.kind_of(content)
    if kind != "text":
        raise ContentError(f"{named} isn't read as a text, but as {kind or 'no kind at all'}")
    try:
        passages = await reading.read(content, kind=kind, name=name)
    except reading.NotReadError as error:
        raise ContentError(f"{named} wasn't read: {error.reason}") from None
    return Document(language, named, name, len(content), tuple(passages))


def languages_of(knowledge: Sequence[Document]) -> list[str]:
    """The knowledge base's languages, in their folders' order."""
    return list(dict.fromkeys(document.language for document in knowledge))


def read_questions(path: Path, knowledge: Sequence[Document]) -> list[Question]:
    """The questions of `path`, in its order, each asked in every language of the
    knowledge base. A file that isn't of the form above, an id twice, a kind not known,
    a language missing, and a section that no passage of the knowledge base is under are
    each the failure its one line is."""
    try:
        said = tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise ContentError(f"{path.name} can't be read: {error}") from None
    entries = said.get("question")
    if set(said) != {"question"} or not isinstance(entries, list) or not entries:
        raise ContentError(f"{path.name} holds no `[[question]]` entries, and nothing else")
    languages = languages_of(knowledge)
    sections = {
        (document.path, passage.heading)
        for document in knowledge
        for passage in document.passages
        if passage.heading is not None
    }
    questions: list[Question] = []
    for number, entry in enumerate(entries, start=1):
        question = _question(entry, languages, f"{path.name}, question {number}")
        if any(earlier.id == question.id for earlier in questions):
            raise ContentError(f"{path.name}: the id {question.id!r} is there twice")
        for language, asked in question.asked.items():
            if asked.gold not in sections:
                raise ContentError(
                    f"{path.name}, {question.id} ({language}): no passage of {asked.gold[0]}"
                    f" is under {asked.gold[1]!r}"
                )
        questions.append(question)
    return questions


def _question(entry: object, languages: Sequence[str], where: str) -> Question:
    """One entry of the questions, as `read_questions` takes it."""
    if not isinstance(entry, dict):
        raise ContentError(f"{where} isn't a table")
    known = {"id", "kind", *languages}
    if set(entry) != known:
        raise ContentError(
            f"{where} holds {', '.join(sorted(entry))}, where it holds exactly"
            f" {', '.join(sorted(known))}"
        )
    question_id, kind = entry["id"], entry["kind"]
    if not isinstance(question_id, str) or not question_id:
        raise ContentError(f"{where}: its id isn't a word")
    if kind not in KINDS:
        raise ContentError(f"{where} ({question_id}): its kind is none of {', '.join(KINDS)}")
    asked = {
        language: _asked(entry[language], f"{where} ({question_id}, {language})")
        for language in languages
    }
    return Question(question_id, kind, asked)


def _asked(table: object, where: str) -> Asked:
    """A question in one language, as `read_questions` takes it."""
    if not isinstance(table, dict) or not {"asked", "document", "heading"} <= set(table):
        raise ContentError(f"{where}: it needs `asked`, `document` and `heading`")
    if not set(table) <= {"asked", "before", "document", "heading"}:
        raise ContentError(f"{where}: it holds more than `asked`, `before`, `document`, `heading`")
    text, before = table["asked"], table.get("before", [])
    document, heading = table["document"], table["heading"]
    if not all(isinstance(each, str) and each.strip() for each in (text, document, heading)):
        raise ContentError(f"{where}: `asked`, `document` and `heading` are texts with words")
    if not isinstance(before, list) or not all(isinstance(each, str) for each in before):
        raise ContentError(f"{where}: `before` is a list of questions")
    return Asked(text, tuple(cast("list[str]", before)), (document, heading))
