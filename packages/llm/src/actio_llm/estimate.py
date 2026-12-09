"""A guess at how many tokens a text is, without the model's own tokenizer.

Two callers need one before, or without, a provider's count:

- **before a request,** to know whether its prompt fits a budget;
- **after a stream that ended early.** A closed stream never sends its last event, and
  some servers report no counts at all, so nobody counted what was read and written.

The guess is three rules, each from what a tokenizer does:

- a digit is a token: numbers are split digit by digit, or nearly;
- a punctuation mark is a token;
- everything else is four bytes to a token, and white space is free, because a space
  travels with the word after it.

Measured against two models' own counts on Ollama, 2026-11-14, for prompts in English,
Turkish, Python, Japanese and JSON full of numbers: the guess came to between 0.90 and
1.26 of the count for `qwen3.5:4b`, and between 0.66 and 1.47 for `granite4:micro`,
whose tokenizer splits Turkish and Japanese finer and keeps digits together. The table
is in this package's README. Counting bytes alone, at three to a token, gave 0.46 for
that JSON: under half.

So the guess can be as much as a third under or a half over, because tokenizers differ.
A caller that must not come out short adds its own margin, and corrects itself with the
provider's count when one arrives.

A thought's signature that an earlier call of a tool is sent back with is guessed at
apart (`signature_tokens`), by the third rule alone, four bytes to a token: only a model
that is sent signatures reads them, and its server reads the thought a signature holds,
never the signature's text digit by digit. Against the Gemini API's counts of
2026-11-28 and 2026-12-01, for the signature of a thought of a thousand tokens and more
it came to between 1.03 and 1.28 of the tokens of the answer that wrote it, and for one
of a short thought, or of none, to 51 to 91 tokens more than the provider counted.
"""

import json
import math
import string
from collections.abc import Sequence

from actio_llm.chat import Assistant, Message, ToolCall, ToolSpec

BYTES_PER_TOKEN = 4
"""For text that is neither digits nor punctuation."""

PER_MESSAGE = 6
"""What a chat template writes around each message: its role, and where it starts and
ends. Measured: about five tokens."""

PER_PROMPT = 10
"""What a chat template adds once: the opening of the answer it asks for. Measured with
two messages: 21 tokens around them in all."""

_ONE_EACH = frozenset(string.digits + string.punctuation)
"""The characters that are a token each. All of them are one byte."""


def tokens_in(text: str) -> int:
    """About how many tokens `text` is: any text, as a model's server sent it too. Half
    of a surrogate pair, which no UTF-8 holds, counts as the three bytes it would take:
    a guess never fails on what it is asked to count."""
    one_each = 0
    spaces = 0  # in bytes: a space outside ASCII takes more than one
    for character in text:
        if character in _ONE_EACH:
            one_each += 1
        elif character.isspace():
            spaces += len(character.encode())
    other = len(text.encode(errors="surrogatepass")) - one_each - spaces
    return one_each + math.ceil(other / BYTES_PER_TOKEN)


def call_tokens(call: ToolCall) -> int:
    """About how many tokens a call of a tool is, as a model writes it, or is sent it
    back in an earlier answer: its name, and its arguments' JSON text, with its
    characters as they are. A model reads and writes the characters, never JSON's
    escapes of them, which would count a letter outside ASCII several times over. Never
    the thought's signature it may carry, which only some models are sent back
    (`signature_tokens`)."""
    return tokens_in(call.name) + tokens_in(json.dumps(call.arguments, ensure_ascii=False))


def signature_tokens(messages: Sequence[Message]) -> int:
    """About how many tokens the thoughts' signatures of a prompt's earlier calls of
    tools are, to a model that is sent them back: each call's signature as its text, at
    `BYTES_PER_TOKEN` bytes a token, rounded up by itself, and an empty one nothing. A
    model's server reads the thought a signature holds, never its digits and marks one
    by one, as `tokens_in` would count them. Half of a surrogate pair counts as the
    three bytes it would take: it never raises.

    Apart from `prompt_tokens`, which every model reads: only some models are sent the
    signatures. The stand-in a client writes itself for a call that has none is in no
    message, and counts nothing: it holds no thought."""
    total = 0
    for message in messages:
        if isinstance(message, Assistant):
            for call in message.tool_calls:
                size = len(call.signature.encode(errors="surrogatepass"))
                total += math.ceil(size / BYTES_PER_TOKEN)
    return total


def prompt_tokens(messages: Sequence[Message], tools: Sequence[ToolSpec] = ()) -> int:
    """About how many tokens a prompt is, to every model: its messages, the tools offered
    with it, and what a chat template adds around them. The thoughts' signatures its
    earlier calls carry are not in it (`signature_tokens`)."""
    total = PER_PROMPT
    for message in messages:
        total += PER_MESSAGE + tokens_in(message.content)
        if isinstance(message, Assistant):
            total += tokens_in(message.reasoning)
            for call in message.tool_calls:
                total += call_tokens(call)
    for tool in tools:
        described = {
            "name": tool.name,
            "description": tool.description,
            "parameters": tool.parameters,
        }
        # Its characters as they are, as a call's arguments are counted (`call_tokens`).
        total += tokens_in(json.dumps(described, ensure_ascii=False))
    return total
