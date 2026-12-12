"""The runs compared: the committed file read as written, each run's name free of the
models file's model's, a file of the test's own read as written, each mistake in one
line, what a run sends its model for each text, and its vectors kept out of the
repository."""

from pathlib import Path

import pytest
from evals.retrieval import runner
from evals.retrieval.compared import ComparedError, Run, named, read_runs, sent
from evals.retrieval.results import file_name_of
from evals.retrieval.tests.conftest import ROOT

QWEN_INSTRUCTION = (
    "Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery:"
)


def test_the_committed_runs_are_read_as_written(model: str) -> None:
    assert read_runs(runner.COMPARED) == [
        Run("snowflake-arctic-embed2", "snowflake-arctic-embed2"),
        Run("snowflake-arctic-embed2-prefixed", "snowflake-arctic-embed2", "query: "),
        Run("qwen3-embedding-0.6b", "qwen3-embedding:0.6b"),
        Run("qwen3-embedding-0.6b-prefixed", "qwen3-embedding:0.6b", QWEN_INSTRUCTION),
        Run("embeddinggemma-300m", "embeddinggemma"),
        Run(
            "embeddinggemma-300m-prefixed",
            "embeddinggemma",
            "task: search result | query: ",
            "title: none | text: ",
        ),
        Run("embeddinggemma-2-270m-bf16", "embeddinggemma-2:270m-bf16-text"),
        Run(
            "embeddinggemma-2-270m-bf16-prefixed",
            "embeddinggemma-2:270m-bf16-text",
            "task: search result | query: ",
            "title: none | text: ",
        ),
        Run("embeddinggemma-2-270m-nvfp4", "embeddinggemma-2:270m"),
        Run(
            "embeddinggemma-2-270m-nvfp4-prefixed",
            "embeddinggemma-2:270m",
            "task: search result | query: ",
            "title: none | text: ",
        ),
        Run("nomic-embed-text-v2-moe", "nomic-embed-text-v2-moe"),
        Run(
            "nomic-embed-text-v2-moe-prefixed",
            "nomic-embed-text-v2-moe",
            "search_query: ",
            "search_document: ",
        ),
    ]
    # None would write the results file of the models file's own model.
    assert all(run.name != file_name_of(model) for run in read_runs(runner.COMPARED))


def written(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "compared.toml"
    path.write_text(text, encoding="utf-8")
    return path


def test_a_file_of_runs_is_read_as_written(tmp_path: Path) -> None:
    path = written(
        tmp_path,
        "# Two runs.\n\n"
        "[[run]]\n"
        'name = "A_run.2"\n'
        'model = "a-model:0.6b"\n'
        'question_prefix = "Ask:\\nQuery:"\n'
        'passage_prefix = "title: none | text: "\n\n'
        "[[run]]\n"
        'name = "plain"\n'
        'model = "a-model:0.6b"\n',
    )
    assert read_runs(path) == [
        Run("A_run.2", "a-model:0.6b", "Ask:\nQuery:", "title: none | text: "),
        Run("plain", "a-model:0.6b", "", ""),
    ]
    assert read_runs(written(tmp_path, "# No run yet.\n")) == []


@pytest.mark.parametrize(
    ("text", "said"),
    [
        ("[[run]\n", "compared.toml can't be read: "),
        ('runs = []\n[[run]]\nname = "a"\nmodel = "m"\n', "compared.toml holds `[[run]]` entries"),
        ('[run]\nname = "a"\nmodel = "m"\n', "compared.toml holds `[[run]]` entries"),
        ('run = ["a"]\n', "compared.toml, run 1 isn't a table"),
        (
            '[[run]]\nname = "a"\nmodel = "m"\nprefix = "x"\n',
            "compared.toml, run 1 holds prefix, where a run holds name, model, question_prefix"
            " and passage_prefix alone",
        ),
        ('[[run]]\nmodel = "m"\n', "compared.toml, run 1 has no name"),
        ('[[run]]\nname = "a"\n', "compared.toml, run 1 has no model"),
        ("[[run]]\nquestion_prefix = ''\n", "compared.toml, run 1 has no name and no model"),
        ('[[run]]\nname = 2\nmodel = "m"\n', "compared.toml, run 1: its name is 1 to 100"),
        ('[[run]]\nname = "a/b"\nmodel = "m"\n', "compared.toml, run 1: its name is 1 to 100"),
        ('[[run]]\nname = ".."\nmodel = "m"\n', "compared.toml, run 1: its name is 1 to 100"),
        ('[[run]]\nname = ""\nmodel = "m"\n', "compared.toml, run 1: its name is 1 to 100"),
        (f'[[run]]\nname = "{"a" * 101}"\nmodel = "m"\n', "compared.toml, run 1: its name is"),
        ('[[run]]\nname = "a"\nmodel = "  "\n', "compared.toml, run 1 (a): its model is a text"),
        ('[[run]]\nname = "a"\nmodel = 3\n', "compared.toml, run 1 (a): its model is a text"),
        (
            f'[[run]]\nname = "a"\nmodel = "{"m" * 201}"\n',
            "compared.toml, run 1 (a): its model is a text with words, of 200 characters",
        ),
        (
            '[[run]]\nname = "a"\nmodel = "m"\n\n[[run]]\nname = "A"\nmodel = "n"\n',
            "compared.toml: the name 'A' is there twice",
        ),
        (
            '[[run]]\nname = "a"\nmodel = "m"\nquestion_prefix = 1\n',
            "compared.toml, run 1 (a): its question_prefix is a text",
        ),
        (
            '[[run]]\nname = "a"\nmodel = "m"\npassage_prefix = ["x"]\n',
            "compared.toml, run 1 (a): its passage_prefix is a text",
        ),
        (
            '[[run]]\nname = "a"\nmodel = "m"\n\n[[run]]\nname = "a"\nmodel = "n"\n',
            "compared.toml: the name 'a' is there twice",
        ),
    ],
)
def test_each_mistake_is_one_line(tmp_path: Path, text: str, said: str) -> None:
    path = written(tmp_path, text)
    with pytest.raises(ComparedError) as failure:
        read_runs(path)
    assert str(failure.value).startswith(said)
    assert "\n" not in str(failure.value)


def test_a_name_of_a_hundred_characters_is_one(tmp_path: Path) -> None:
    path = written(tmp_path, f'[[run]]\nname = "{"a" * 100}"\nmodel = "m"\n')
    assert read_runs(path) == [Run("a" * 100, "m")]


def test_a_models_name_is_held_as_the_models_file_holds_one(tmp_path: Path) -> None:
    """The white space at its ends taken away, and 200 characters at the most then."""
    path = written(tmp_path, f'[[run]]\nname = "a"\nmodel = "  {"m" * 200} "\n')
    assert read_runs(path) == [Run("a", "m" * 200)]


def test_a_name_the_file_doesnt_have_is_said_with_those_it_has(tmp_path: Path) -> None:
    runs = [Run("one", "m"), Run("two", "m")]
    path = tmp_path / "compared.toml"
    assert named(runs, "two", path) == runs[1]
    with pytest.raises(ComparedError) as failure:
        named(runs, "three", path)
    assert str(failure.value) == "compared.toml has no run named 'three': it has one, two"
    with pytest.raises(ComparedError) as failure:
        named([], "one", path)
    assert str(failure.value) == "compared.toml has no run named 'one': it has none"


def test_each_text_is_sent_after_its_prefix() -> None:
    run = Run("a", "m", "query: ", "title: none | text: ")
    assert sent(run, passages={"A passage."}, questions={"A question?", "A second text."}) == {
        "A passage.": "title: none | text: A passage.",
        "A question?": "query: A question?",
        "A second text.": "query: A second text.",
    }


def test_a_text_both_a_passage_and_a_question_with_other_prefixes_is_refused() -> None:
    both = {"Both a passage and a question."}
    with pytest.raises(ComparedError) as failure:
        sent(Run("a", "m", "query: ", ""), passages=both, questions=both)
    assert str(failure.value) == (
        "The run a sends a passage and a question with other prefixes, and 1 texts are both,"
        " the first 'Both a passage and a question.': a vector is kept under its text, which"
        " can't have two. Nothing was recorded."
    )
    # With the same prefix before both, the text is sent the same either way.
    assert sent(Run("a", "m", "same: ", "same: "), passages=both, questions=both) == {
        "Both a passage and a question.": "same: Both a passage and a question."
    }


def test_the_compared_runs_vectors_are_kept_out_of_the_repository() -> None:
    """Read from `.gitignore`'s text, not asked of git: a copy of the tree without its
    history holds it too."""
    ignored = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
    assert f"{runner.COMPARED_VECTORS.relative_to(ROOT).as_posix()}/" in ignored
    assert runner.COMPARED_VECTORS != runner.VECTORS
