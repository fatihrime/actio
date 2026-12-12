"""The committed knowledge base and questions are sound: every document read by the
product's reader as a Markdown text, twin for twin in the two languages, each saying it
is fictional; and the questions as many of each kind as the eval says, each asked in both
languages, answered by one section of each, which a passage of it is under."""

import re
from collections import Counter
from pathlib import Path

import pytest
from evals.retrieval.content import KINDS, ContentError, Document, Question, read_questions
from evals.retrieval.runner import KNOWLEDGE

from actio.knowledge.documents import kind_of

FICTIONAL = {
    "en": "Velora Cycles is a fictional company",
    "tr": "Velora Cycles hayali bir şirkettir",
}
"""How each document says, in its first passage, that it is made up."""
COUNTED = {"clear": 36, "exact": 10, "follow-up": 14}


def by_language(knowledge: list[Document]) -> dict[str, list[Document]]:
    documents: dict[str, list[Document]] = {}
    for document in knowledge:
        documents.setdefault(document.language, []).append(document)
    return documents


def sections_of(document: Document) -> list[str | None]:
    """A document's headings, each once, in its order: its sections."""
    return list(dict.fromkeys(passage.heading for passage in document.passages))


def test_every_document_is_a_markdown_text_with_headings(knowledge: list[Document]) -> None:
    assert sorted(path.name for path in KNOWLEDGE.iterdir()) == ["en", "tr"]
    for document in knowledge:
        assert document.name.endswith(".md")
        assert kind_of((KNOWLEDGE / document.path).read_bytes()) == "text"
        assert document.passages, document.path
        # A heading for every passage: none stands outside the document's title.
        assert all(passage.heading for passage in document.passages), document.path
        assert all(passage.text.strip() for passage in document.passages), document.path


def test_twins_have_the_same_sections(knowledge: list[Document]) -> None:
    documents = by_language(knowledge)
    assert len(documents["en"]) == len(documents["tr"]) == 5
    for english, turkish in zip(documents["en"], documents["tr"], strict=True):
        # A twin is named by its number in each language.
        assert english.name.split("-")[0] == turkish.name.split("-")[0]
        assert len(sections_of(english)) == len(sections_of(turkish)), english.path


def test_every_document_says_it_is_fictional(knowledge: list[Document]) -> None:
    for document in knowledge:
        first = document.passages[0]
        assert first.heading is not None
        assert " > " not in first.heading, f"{document.path} begins with no text under its title"
        assert FICTIONAL[document.language] in first.text, document.path
        assert "Actio" in first.text, document.path


def test_the_questions_are_counted_by_kind(questions: list[Question]) -> None:
    assert Counter(question.kind for question in questions) == COUNTED
    assert set(COUNTED) == set(KINDS)


def test_the_ids_are_unique(questions: list[Question]) -> None:
    ids = [question.id for question in questions]
    assert len(ids) == len(set(ids))


def test_every_question_is_asked_in_both_languages_and_no_two_alike(
    questions: list[Question],
) -> None:
    for language in ("en", "tr"):
        texts = [question.asked[language].text.strip() for question in questions]
        assert all(texts)
        assert len(texts) == len(set(texts)), language


def test_a_follow_up_alone_has_questions_before_it(questions: list[Question]) -> None:
    for question in questions:
        for language in ("en", "tr"):
            before = question.asked[language].before
            if question.kind == "follow-up":
                assert 1 <= len(before) <= 3, (question.id, language)
                assert all(text.strip() for text in before), (question.id, language)
            else:
                assert before == (), (question.id, language)


def test_every_gold_is_a_section_of_its_language(
    knowledge: list[Document], questions: list[Question]
) -> None:
    sections = {
        (document.path, passage.heading) for document in knowledge for passage in document.passages
    }
    for question in questions:
        assert set(question.asked) == {"en", "tr"}
        for language, asked in question.asked.items():
            document, heading = asked.gold
            assert document.startswith(f"{language}/"), (question.id, language)
            assert (document, heading) in sections, (question.id, language)


def test_a_question_whose_section_no_passage_has_is_refused(
    tmp_path: Path, knowledge: list[Document]
) -> None:
    written = tmp_path / "questions.toml"
    written.write_text(
        "[[question]]\n"
        'id = "nowhere"\n'
        'kind = "clear"\n'
        'en.asked = "Where is it?"\n'
        'en.document = "en/1-models.md"\n'
        'en.heading = "Velora Cycles: the models > A model we never made"\n'
        'tr.asked = "Nerede?"\n'
        'tr.document = "tr/1-modeller.md"\n'
        'tr.heading = "Velora Cycles: modeller"\n',
        encoding="utf-8",
    )
    with pytest.raises(ContentError, match=re.escape("nowhere (en): no passage of en/1-models.md")):
        read_questions(written, knowledge)
