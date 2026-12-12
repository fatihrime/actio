"""The store of recorded vectors: what is written of the same texts is the same bytes
whatever their order, a vector read back is the float32 that was written, its index says
the prefixes the model was sent, no file is over the bound, and the committed store holds
exactly the texts a run asks for."""

import json
import random
import struct
from pathlib import Path

import pytest
from evals.retrieval import runner, store
from evals.retrieval.results import file_name_of
from evals.retrieval.tests.conftest import Committed

from actio.knowledge.models import VECTOR_LENGTH

ABOUT = store.About(
    "a-model", "a-provider", 4, "2026-12-12", "a made-up machine", "ask:\n", "title: none | "
)


def vectors_of(texts: list[str], length: int = 4) -> dict[bytes, list[float]]:
    """Made-up vectors, each text's own, of numbers float32 can't hold exactly."""
    drawn = random.Random(7)
    return {store.key_of(text): [drawn.uniform(-1, 1) for _ in range(length)] for text in texts}


def written(folder: Path) -> dict[str, bytes]:
    return {path.name: path.read_bytes() for path in sorted(folder.iterdir())}


def test_the_same_texts_in_another_order_write_the_same_bytes(tmp_path: Path) -> None:
    texts = [f"a passage about bell {number}" for number in range(50)]
    vectors = vectors_of(texts)
    backwards = dict(reversed(list(vectors.items())))
    store.write(tmp_path / "one", ABOUT, vectors)
    store.write(tmp_path / "two", ABOUT, backwards)
    assert written(tmp_path / "one") == written(tmp_path / "two")
    assert store.files_of(vectors, 4) == store.files_of(backwards, 4)


def test_a_vector_read_back_is_the_float32_written(tmp_path: Path) -> None:
    texts = ["Which brakes stop the Osprey?", "Hangi frenler Osprey'i durdurur?"]
    vectors = vectors_of(texts)
    store.write(tmp_path, ABOUT, vectors)
    kept = store.read(tmp_path)
    assert kept.about == ABOUT
    for text in texts:
        wanted = vectors[store.key_of(text)]
        as_float32 = [struct.unpack("<f", struct.pack("<f", number))[0] for number in wanted]
        assert kept.vector_of(text) == tuple(as_float32)
        assert kept.vector_of(text) != tuple(wanted)
    assert kept.vector_of("a text never written") is None


def test_the_index_says_what_the_model_was_sent_before_each_text(tmp_path: Path) -> None:
    store.write(tmp_path, ABOUT, vectors_of(["one text"]))
    said = json.loads((tmp_path / store.INDEX).read_text(encoding="utf-8"))
    assert (said["question_prefix"], said["passage_prefix"]) == ("ask:\n", "title: none | ")
    assert store.read(tmp_path).about == ABOUT


@pytest.mark.parametrize("key", ["question_prefix", "passage_prefix"])
def test_an_index_without_a_prefix_is_no_stores(tmp_path: Path, key: str) -> None:
    store.write(tmp_path, ABOUT, vectors_of(["one text"]))
    index = tmp_path / store.INDEX
    said = json.loads(index.read_text(encoding="utf-8"))
    del said[key]
    index.write_text(json.dumps(said), encoding="utf-8")
    with pytest.raises(store.StoreError, match="isn't a store's index"):
        store.read(tmp_path)


@pytest.mark.parametrize(
    ("key", "value"), [("question_prefix", None), ("passage_prefix", 0), ("passage_prefix", [""])]
)
def test_an_index_whose_prefix_is_no_text_is_no_stores(
    tmp_path: Path, key: str, value: object
) -> None:
    store.write(tmp_path, ABOUT, vectors_of(["one text"]))
    index = tmp_path / store.INDEX
    said = json.loads(index.read_text(encoding="utf-8"))
    said[key] = value
    index.write_text(json.dumps(said), encoding="utf-8")
    with pytest.raises(store.StoreError, match="isn't a store's index"):
        store.read(tmp_path)


def test_no_file_is_over_the_bound(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # A record of 4 numbers is 48 bytes: 1,000 of them in 16 files would be some 3 kB a
    # file, so a bound of 20 records takes a second digit of the digests.
    monkeypatch.setattr(store, "FILE_AT_MOST", 20 * (store.KEY_LENGTH + 4 * 4))
    texts = [f"text {number}" for number in range(1_000)]
    files = store.write(tmp_path, ABOUT, vectors_of(texts))
    sizes = {path.name: path.stat().st_size for path in tmp_path.glob("*.bin")}
    assert files == len(sizes) > 16
    assert all(len(name) == len("00.bin") for name in sizes)
    assert max(sizes.values()) <= store.FILE_AT_MOST
    assert len(store.read(tmp_path).vectors) == 1_000


def test_a_store_written_again_holds_its_new_texts_alone(tmp_path: Path) -> None:
    store.write(tmp_path, ABOUT, vectors_of([f"old {number}" for number in range(40)]))
    store.write(tmp_path, ABOUT, vectors_of(["new"]))
    assert len(list(tmp_path.glob("*.bin"))) == 1
    assert set(store.read(tmp_path).vectors) == {store.key_of("new")}


def test_a_vector_of_another_length_is_refused(tmp_path: Path) -> None:
    with pytest.raises(store.StoreError, match="a vector of 3 numbers"):
        store.write(tmp_path, ABOUT, {store.key_of("short"): [0.1, 0.2, 0.3]})


def test_a_folder_without_an_index_holds_no_store(tmp_path: Path) -> None:
    with pytest.raises(store.StoreError, match="holds no recorded vectors"):
        store.read(tmp_path)


def test_a_file_cut_short_is_refused(tmp_path: Path) -> None:
    store.write(tmp_path, ABOUT, vectors_of(["one text"]))
    (path,) = tmp_path.glob("*.bin")
    path.write_bytes(path.read_bytes()[:-1])
    with pytest.raises(store.StoreError, match="isn't a whole number of vectors"):
        store.read(tmp_path)


def test_the_committed_store_holds_what_a_run_asks_and_nothing_else(
    committed: Committed, model: str
) -> None:
    assert set(committed.kept.vectors) == {store.key_of(text) for text in committed.texts}
    assert committed.kept.about.model == model
    assert committed.kept.about.length == VECTOR_LENGTH
    # The models file's model is sent nothing before a text, as the product sends it.
    assert committed.kept.about.question_prefix == committed.kept.about.passage_prefix == ""
    assert all(len(vector) == VECTOR_LENGTH for vector in committed.kept.vectors.values())
    folder = runner.VECTORS / file_name_of(model)
    assert all(path.stat().st_size <= store.FILE_AT_MOST for path in folder.iterdir())
