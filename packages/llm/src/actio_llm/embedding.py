"""Texts turned into vectors: what an adapter that embeds returns, and the rules every
such adapter keeps, written once.

A model that embeds reads a text and answers a list of numbers, its vector, so that two
texts that mean alike have vectors that point alike (their cosine is near 1). Actio
searches documents by meaning with them (ADR 0054). The rules:

- **No texts:** nothing is sent, and nothing comes back.
- **One `str` given as the texts** is the caller's mistake, which would be sent letter
  by letter: a `TypeError`, before anything is sent (`to_embed`).
- **A text that is empty, or white space alone,** is the caller's mistake too: a
  `ValueError`, before anything is sent, which names the text by its place, from 0, and
  never quotes it (`to_embed`).
- **The answer is checked:** one vector for each text, in the texts' order, each a list
  of finite numbers, all of one length, 1 at the least. Anything else is the provider's
  `ProviderError`, said by counts, never by a text or a number of a vector
  (`vectors_of`). A whole number comes out as a float.
- **A text is never cut by the adapter,** and a server that can be told not to cut one
  is told: Ollama's native route, which then refuses a text too long for the model, a
  `ContextOverflowError`. OpenAI's API has no way to say it: a server that speaks it
  refuses such a text or cuts it, as it does by itself, and Ollama's own route of that
  form cut one without a word (ADR 0054). Whoever embeds cuts a long text first.
- **It is given as long as a load ahead,** the shorter of `Timeouts.first_event_s` and
  `Timeouts.answer_s`, from the moment it is sent, and never the small calls'
  `Timeouts.request_s` (`embedding_time`): many texts at once take seconds.
- **No error the adapters write themselves holds a text that was sent.** A refusal is
  said in the server's own words, as a chat's is, and those may quote what the server
  was sent: so a caller logs an error's kind, never its text.

One rule is the Ollama adapter's alone: a model that can't embed is never sent texts,
since the server says what a model can do. A server that speaks OpenAI's API doesn't,
and is sent the texts whatever model is named.
"""

import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol, runtime_checkable

from actio_llm.errors import ProviderError
from actio_llm.wire import Timeouts


@dataclass(frozen=True, slots=True)
class Embedded:
    """What a model's server answered for some texts."""

    vectors: list[list[float]] = field(hash=False)
    """One vector for each text, in the texts' order: all of one length, the model's
    own."""
    input_tokens: int | None
    """How many tokens the server counted for the request, its texts together. `None`
    when it said none."""


@runtime_checkable
class Embeds(Protocol):
    """A provider whose server can turn texts into vectors. Both adapters can, given a
    model that embeds.

    `isinstance(provider, Embeds)` says whether a provider can."""

    async def embed(self, model: str, texts: Sequence[str]) -> Embedded:
        """The vectors `model` gives `texts`, one for each, in their order."""
        ...


def to_embed(texts: Sequence[str]) -> list[str]:
    """`texts` as a list, each known to be a text that says something: what a request
    sends. Raises before anything is sent: `TypeError` for one `str` in the place of
    the texts, which would be sent letter by letter, and for an item that is no `str`;
    `ValueError` for a text that is empty, or white space alone, named by its place,
    from 0, and never quoted."""
    if isinstance(texts, str):
        raise TypeError("the texts are one str, which would be embedded letter by letter")
    sending = list(texts)
    for place, text in enumerate(sending):
        if not isinstance(text, str):
            raise TypeError(f"text {place} is no str")
        if not text.strip():
            raise ValueError(f"text {place} is empty, or white space alone: nothing to embed")
    return sending


def embedding_time(timeouts: Timeouts) -> float:
    """How long a request of texts is given, from the moment it is sent to its answer
    read whole: as long as a load ahead, the shorter of the time to begin an answer and
    the time for a whole one. Never `request_s`, the small calls' few seconds: 64
    passages took 7.3 s on Ollama (ADR 0054)."""
    return min(timeouts.first_event_s, timeouts.answer_s)


def counted(value: object) -> int | None:
    """A count of tokens as a server wrote it: a whole number of 0 or more, never `true`,
    which Python would count as 1. `None` for anything else."""
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    return None


def vectors_of(provider: str, given: object, count: int) -> list[list[float]]:
    """The vectors a server answered for `count` texts, as `given`, in the texts' order,
    each number a float: exactly one for each text, each a list of numbers, `int` or
    `float` but never `bool`, every one finite, all of one length, 1 at the least.
    Anything else is a `ProviderError` that names `provider` and says what is wrong by
    counts and places: never a text, nor a number of a vector."""
    if not isinstance(given, list):
        raise ProviderError(f"{provider} sent no list of vectors")
    if len(given) != count:
        raise ProviderError(f"{provider} sent {len(given)} vectors for {count} texts")
    vectors: list[list[float]] = []
    for place, vector in enumerate(given):
        if not isinstance(vector, list) or not vector:
            raise ProviderError(f"{provider} sent vector {place} as no list of numbers")
        numbers = [_number(value) for value in vector]
        wrong = sum(number is None for number in numbers)
        if wrong:
            raise ProviderError(
                f"{provider} sent vector {place} with {wrong} of its {len(vector)} values"
                " no finite number"
            )
        if vectors and len(numbers) != len(vectors[0]):
            raise ProviderError(
                f"{provider} sent vector {place} of {len(numbers)} numbers,"
                f" and vector 0 of {len(vectors[0])}"
            )
        vectors.append([number for number in numbers if number is not None])
    return vectors


def _number(value: object) -> float | None:
    """`value` as a float, when it is a finite number: never `true` or `false`, nor
    `NaN` or an infinity, which a JSON reader takes from a server that writes them bare,
    nor a whole number too large for a float."""
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    try:
        number = float(value)
    except OverflowError:
        return None
    return number if math.isfinite(number) else None
