"""The Embeddings endpoint: vectors a test can predict, in OpenAI's wire format."""

import base64
import math
import struct
from typing import Any

import httpx
import pytest

from actio_fakellm.app import QUIET, create_app, vector_of, words_of

pytestmark = pytest.mark.anyio

URL = "/v1/embeddings"
SHOP = "Velora Cycles opens at nine."
CHAIN = "Zincir yağı kasanın yanında satılır."

VELORA_CYCLES = {
    17: -0.25,
    28: 0.25,
    70: -0.25,
    120: -0.25,
    131: -0.25,
    157: 0.25,
    357: -0.25,
    391: 0.25,
    447: -0.25,
    658: 0.25,
    689: -0.25,
    824: 0.25,
    832: 0.25,
    892: 0.25,
    930: -0.25,
    938: -0.25,
}
"""The numbers of the vector of "Velora Cycles" that aren't 0, by their place, as the fake
gives them in any process on any machine: two words, each 1 or -1 at eight places, and
no place shared, scaled to length 1. Written here, not worked out: a digest that changed,
or Python's own `hash`, which is salted in each process, moves them."""


async def embedded(client: httpx.AsyncClient, **request: Any) -> dict[str, Any]:
    """The answer to a request of the fake's own model, unless it names another."""
    response = await client.post(URL, json={"model": "fake-chat"} | request)
    assert response.status_code == 200, response.text
    body: dict[str, Any] = response.json()
    return body


def cosine(one: list[float], other: list[float]) -> float:
    return sum(a * b for a, b in zip(one, other, strict=True)) / (
        math.hypot(*one) * math.hypot(*other)
    )


async def test_each_text_gets_its_vector_in_order_with_its_tokens(
    client: httpx.AsyncClient,
) -> None:
    body = await embedded(client, input=[SHOP, CHAIN])

    assert body == {
        "object": "list",
        "data": [
            {"object": "embedding", "index": 0, "embedding": vector_of(SHOP)},
            {"object": "embedding", "index": 1, "embedding": vector_of(CHAIN)},
        ],
        "model": "fake-chat",
        # Each word, with the white space after it, is a token, as in a chat.
        "usage": {"prompt_tokens": 5 + 5, "total_tokens": 5 + 5},
    }


async def test_a_texts_vector_is_the_same_numbers_in_every_process(
    client: httpx.AsyncClient,
) -> None:
    [entry] = (await embedded(client, input=["Velora Cycles"]))["data"]

    vector = entry["embedding"]
    assert len(vector) == 1024
    assert {place: number for place, number in enumerate(vector) if number} == VELORA_CYCLES


async def test_one_text_given_alone_is_one_vector(client: httpx.AsyncClient) -> None:
    body = await embedded(client, input=SHOP)

    assert [entry["embedding"] for entry in body["data"]] == [vector_of(SHOP)]
    assert body["usage"]["prompt_tokens"] == 5


async def test_the_order_of_the_words_and_their_case_change_nothing() -> None:
    assert vector_of("Velora Cycles opens at nine") == vector_of("NINE at opens cycles velora")
    assert vector_of("İSTANBUL") == vector_of("İstanbul")


@pytest.mark.parametrize("typed", ["İZMİR", "İzmir", "IZMIR", "Izmir", "ızmır"])
async def test_turkish_capitals_are_the_word_in_small_letters(typed: str) -> None:
    """Python's `lower` leaves the dotless ı as it is, and makes of the dotted capital İ an
    i and a dot of its own: left so, each of these would be another word, and a question
    typed in capitals would find nothing."""
    assert words_of(typed) == ["izmir"]
    assert vector_of(typed) == vector_of("izmir")


async def test_a_letter_and_its_accent_are_one_character_however_they_were_typed() -> None:
    """ "café" with its é as one character, and as an e and an accent after it: one word,
    where the accent, which is no word character, would cut the second in two."""
    one, two = "café açılıyor", "café açılıyor"
    assert one != two

    assert words_of(one) == words_of(two) == ["café", "açiliyor"]
    assert vector_of(one) == vector_of(two)


async def test_texts_that_share_words_are_nearer_than_texts_that_share_none() -> None:
    """A Turkish question, the passage that answers it in the same words, and one in
    other words: the first is the nearest, as a test of a search would say beforehand."""
    question = vector_of("Zincir yağı nerede satılır?")
    answering, other = vector_of(CHAIN), vector_of(SHOP)

    assert cosine(question, answering) > 0.4
    assert cosine(question, answering) > cosine(question, other)
    assert cosine(question, other) == 0  # no place of theirs meets


@pytest.mark.parametrize("text", [SHOP, CHAIN, "a", "the the the"])
async def test_every_vector_has_length_one(text: str) -> None:
    assert math.isclose(math.hypot(*vector_of(text)), 1.0)


async def test_a_text_without_a_word_has_one_fixed_vector_of_length_one(
    client: httpx.AsyncClient,
) -> None:
    body = await embedded(client, input=["...", "?! --"])

    first, second = (entry["embedding"] for entry in body["data"])
    assert first == second == [1.0] + [0.0] * 1023


async def test_the_dimensions_asked_for_are_how_many_numbers_a_vector_has(
    client: httpx.AsyncClient,
) -> None:
    [entry] = (await embedded(client, input=[SHOP], dimensions=256))["data"]

    assert len(entry["embedding"]) == 256
    assert entry["embedding"] == vector_of(SHOP, 256)
    assert math.isclose(math.hypot(*entry["embedding"]), 1.0)


@pytest.mark.parametrize("dimensions", [1, 4096])
async def test_the_fewest_and_the_most_numbers_a_vector_may_have_are_taken(
    client: httpx.AsyncClient, dimensions: int
) -> None:
    [entry] = (await embedded(client, input=[SHOP], dimensions=dimensions))["data"]

    assert len(entry["embedding"]) == dimensions
    assert math.isclose(math.hypot(*entry["embedding"]), 1.0)


async def test_base64_is_the_numbers_as_little_endian_32_bit_floats(
    client: httpx.AsyncClient,
) -> None:
    """As OpenAI's API writes them, and its SDK asks for them unless told otherwise."""
    [entry] = (await embedded(client, input=["Velora Cycles"], encoding_format="base64"))["data"]

    packed = base64.b64decode(entry["embedding"])
    assert len(packed) == 4 * 1024
    # -0.25 at place 17, written as a 32-bit float, its lowest byte first.
    assert packed[4 * 17 : 4 * 18] == b"\x00\x00\x80\xbe"
    unpacked = struct.unpack("<1024f", packed)
    assert {place: number for place, number in enumerate(unpacked) if number} == VELORA_CYCLES


async def test_every_name_the_fake_serves_embeds() -> None:
    transport = httpx.ASGITransport(app=create_app(models=["fake-chat", QUIET, "fake-embed"]))
    async with httpx.AsyncClient(transport=transport, base_url="http://fakellm") as client:
        for model in ("fake-chat", QUIET, "fake-embed"):
            body = await embedded(client, model=model, input=[SHOP])

            assert body["model"] == model
            assert body["data"][0]["embedding"] == vector_of(SHOP)


async def test_no_directive_applies_to_a_text(client: httpx.AsyncClient) -> None:
    """A text is only words: one that would script a chat's reply is embedded as the
    words it holds."""
    body = await embedded(client, input=["[[fail: 503]] [[delay: 30]] hello"])

    assert body["data"][0]["embedding"] == vector_of("fail 503 delay 30 hello")


async def test_a_member_the_fake_doesnt_know_is_ignored(client: httpx.AsyncClient) -> None:
    body = await embedded(client, input=[SHOP], user="a-reader")

    assert body["data"][0]["embedding"] == vector_of(SHOP)


async def test_a_model_the_fake_doesnt_serve_is_the_chats_404(client: httpx.AsyncClient) -> None:
    response = await client.post(URL, json={"model": "gpt-9", "input": [SHOP]})

    assert response.status_code == 404
    assert response.json() == {
        "error": {
            "message": "The model `gpt-9` does not exist.",
            "type": "invalid_request_error",
            "param": "model",
            "code": "model_not_found",
        }
    }


@pytest.mark.parametrize(
    "request_body",
    [
        {"input": ""},
        {"input": []},
        {"input": [SHOP, ""]},
        {"input": [SHOP, 7]},
        {},
        {"input": [SHOP], "encoding_format": "hex"},
        {"input": [SHOP], "dimensions": 0},
        {"input": [SHOP], "dimensions": 4097},
        {"input": [SHOP], "dimensions": "256"},
        {"input": [SHOP], "dimensions": 256.0},
        {"input": [SHOP], "dimensions": True},
    ],
    ids=[
        "an empty text",
        "no texts",
        "an empty text among others",
        "a number among the texts",
        "no input",
        "an encoding nobody wrote",
        "no numbers",
        "too many numbers",
        "numbers in quotes",
        "numbers as a fraction",
        "numbers that are a yes",
    ],
)
async def test_a_request_that_cant_be_embedded_is_a_400(
    client: httpx.AsyncClient, request_body: dict[str, Any]
) -> None:
    response = await client.post(URL, json={"model": "fake-chat"} | request_body)

    assert response.status_code == 400
    assert response.json()["error"]["type"] == "invalid_request_error"
