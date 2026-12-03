"""The guess at a text's tokens: its three rules, and what it adds for a whole prompt.

How close the guess comes to a real tokenizer can't be shown here: `test_ollama_live.py`
compares it with a server's own count.
"""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from actio_llm import Assistant, Message, System, ToolCall, ToolResult, ToolSpec, User
from actio_llm.estimate import (
    PER_MESSAGE,
    PER_PROMPT,
    call_tokens,
    prompt_tokens,
    signature_tokens,
    tokens_in,
)


@pytest.mark.parametrize(
    ("text", "tokens"),
    [
        ("", 0),
        ("word", 1),  # four bytes to a token
        ("words", 2),  # rounded up
        ("two words", 2),  # the space is free: it travels with the word after it
        ("   \n\t  ", 0),
        ("2026", 4),  # a digit is a token
        ("1,250.00", 8),  # and so is a punctuation mark
        ('{"id": 42}', 2 + 5 + 1),  # two digits, five marks, and `id`
        ("çay", 1),  # four bytes: `ç` takes two
        ("自転車", 3),  # nine bytes
        ("\ud83d", 1),  # half a surrogate pair: the three bytes it would take
        ("a\ud800b", 2),  # five bytes
    ],
)
def test_a_text_is_counted_by_three_rules(text: str, tokens: int) -> None:
    assert tokens_in(text) == tokens


@given(st.text(st.characters(exclude_categories=[])), st.text(st.characters(exclude_categories=[])))
def test_a_text_that_no_utf8_holds_is_counted_all_the_same(first: str, second: str) -> None:
    """Any text at all, half a surrogate pair too, which a model's server can send when
    it cuts an emoji in two: the guess is asked to count what a model wrote before
    anything made it storable, and an error here would fail the answer."""
    assert 0 <= tokens_in(first) <= tokens_in(first + second)
    # An emoji whose halves came in two pieces counts no less than the halves joined.
    assert tokens_in("\ud83d") + tokens_in("\ude00") >= tokens_in("😀") > 0


def test_numbers_are_not_counted_like_words() -> None:
    """Counting bytes alone, a page of numbers came out under half of what the model
    made of it. Each digit is a token of its own."""
    prose = "the chain climbs onto the next sprocket " * 10
    numbers = "4821 1250 9995 1499 2026 1100 4200 8090 " * 10

    assert len(prose) == len(numbers)
    assert tokens_in(numbers) == 320  # every digit
    assert tokens_in(prose) < tokens_in(numbers) / 3


@given(st.text(), st.text())
def test_a_longer_text_is_never_fewer_tokens(first: str, second: str) -> None:
    assert tokens_in(first + second) >= tokens_in(first)
    # Rounding up twice can't come to less than rounding up once.
    assert tokens_in(first) + tokens_in(second) >= tokens_in(first + second)


@given(st.text())
def test_a_text_is_at_most_a_token_a_byte(text: str) -> None:
    assert 0 <= tokens_in(text) <= len(text.encode())


def test_a_prompt_adds_what_a_chat_template_writes_around_each_message() -> None:
    messages: list[Message] = [System("word"), User("two words")]

    assert prompt_tokens(messages) == PER_PROMPT + 2 * PER_MESSAGE + 1 + 2


def test_a_prompt_counts_what_a_tool_loop_sends_back() -> None:
    call = ToolCall("call-1", "lookup", {"sku": "VC42"})
    plain: list[Message] = [User("Is it in stock?"), Assistant("Let me look.")]
    looped: list[Message] = [
        User("Is it in stock?"),
        Assistant("Let me look.", tool_calls=(call,), reasoning="I should check."),
        ToolResult("call-1", "lookup", "3 left"),
    ]

    extra = prompt_tokens(looped) - prompt_tokens(plain)

    assert extra == (
        tokens_in("I should check.")
        + tokens_in("lookup")
        + tokens_in('{"sku": "VC42"}')
        + PER_MESSAGE
        + tokens_in("3 left")
    )


def test_a_call_a_model_writes_counts_as_one_sent_back_in_a_prompt() -> None:
    """Its name and its arguments' text: so an answer that is a call alone is never
    counted as nothing, and the same call costs the same written and read again."""
    call = ToolCall("call-1", "lookup", {"sku": "VC42"})
    with_call: list[Message] = [Assistant(tool_calls=(call,))]

    assert call_tokens(call) == tokens_in("lookup") + tokens_in('{"sku": "VC42"}')
    assert call_tokens(ToolCall("c", "x", {})) > 0
    assert prompt_tokens(with_call) - prompt_tokens([Assistant()]) == call_tokens(call)


def test_a_calls_signature_adds_nothing_to_a_calls_guess_or_a_prompts() -> None:
    """What a model's server gave with a call goes back with it, and is counted apart
    (`signature_tokens`), since only some models are sent it: written or sent back, a
    call counts as its name and arguments alone, and a prompt as every model reads it."""
    call = ToolCall("call-1", "lookup", {"sku": "VC42"})
    signed = ToolCall("call-1", "lookup", {"sku": "VC42"}, "Q2lj" * 176)
    looped: list[Message] = [User("Is it in stock?"), Assistant(tool_calls=(call,))]
    looped_signed: list[Message] = [User("Is it in stock?"), Assistant(tool_calls=(signed,))]

    assert call_tokens(signed) == call_tokens(call)
    assert prompt_tokens(looped_signed) == prompt_tokens(looped)


def sent_back(*signatures: str) -> Assistant:
    """An earlier answer whose calls carry these signatures, one call each."""
    return Assistant(
        tool_calls=tuple(
            ToolCall(f"call-{n}", "lookup", {"sku": "VC42"}, signature)
            for n, signature in enumerate(signatures)
        )
    )


@pytest.mark.parametrize(
    ("signature", "tokens"),
    [
        ("", 0),
        ("Q", 1),
        ("Q2lj", 1),
        ("Q2ljQ", 2),
        ("Q2lj" * 100, 100),
        ("\ud800", 1),  # half a surrogate pair: the three bytes it would take
        ("ğ" * 6, 3),  # by its bytes, twelve, where its six characters would be two tokens
    ],
    ids=["empty", "1 byte", "4 bytes", "5 bytes", "400 bytes", "half a pair", "two-byte letters"],
)
def test_a_signature_sent_back_is_four_bytes_a_token_rounded_up(
    signature: str, tokens: int
) -> None:
    messages: list[Message] = [User("Is it in stock?"), sent_back(signature)]

    assert signature_tokens(messages) == tokens


def test_eight_digits_of_a_signature_are_two_tokens_where_a_texts_are_eight() -> None:
    """Never digit by digit, as `tokens_in` counts a text: a signature is base64, full of
    digits and marks, and its server reads the thought it holds."""
    assert (signature_tokens([sent_back("12345678")]), tokens_in("12345678")) == (2, 8)


def test_a_prompt_without_a_signature_has_none_to_count() -> None:
    """No call, and a call that carries none: a call's id, name and arguments are
    `prompt_tokens`' to count."""
    unsigned = Assistant(tool_calls=(ToolCall("call-1", "lookup", {"sku": "VC42"}),))

    assert signature_tokens([]) == 0
    assert signature_tokens([User("Is it in stock?"), Assistant("Let me look.")]) == 0
    assert signature_tokens([User("Is it in stock?"), unsigned]) == 0


def test_the_signatures_of_several_calls_are_each_rounded_up_and_added() -> None:
    """Two calls of one answer, and a call of another answer: 1 byte, 5 bytes and 3, each
    rounded up by itself, where the nine bytes joined would be 3 tokens."""
    messages: list[Message] = [
        User("Is it in stock?"),
        sent_back("Q", "Q2ljQ"),
        ToolResult("call-0", "lookup", "3 left"),
        ToolResult("call-1", "lookup", "2 left"),
        sent_back("Q2l"),
    ]

    assert signature_tokens(messages) == 1 + 2 + 1


def test_a_signature_in_a_persons_words_is_no_signature() -> None:
    """Only a call of an earlier answer carries one: the same text in a question is
    `prompt_tokens`' to count, as any text."""
    signature = "Q2lj" * 100

    assert signature_tokens([User(signature), System(signature), Assistant(signature)]) == 0


def test_a_prompt_counts_the_tools_offered_with_it() -> None:
    messages = [User("Is it in stock?")]
    tool = ToolSpec("lookup", "Look a part up by its number.", {"type": "object"})

    with_tool = prompt_tokens(messages, [tool])

    assert with_tool > prompt_tokens(messages) + tokens_in("Look a part up by its number.")
    assert prompt_tokens(messages, [tool, tool]) - with_tool == with_tool - prompt_tokens(messages)


def test_a_tool_and_a_call_are_counted_with_their_characters_as_they_are() -> None:
    """Never by JSON's escapes of them, `\\u015f` for `ş`: counted so, a tool described
    in Turkish came to 102 tokens for 86, and one in Japanese to 157 for 82, where the
    same tool in English is 84 either way."""
    messages = [User("Hava nasıl?")]
    tool = ToolSpec("hava", "Bir şehirdeki hava durumu, şu anda.", {"type": "object"})
    as_it_is = (
        '{"name": "hava", "description": "Bir şehirdeki hava durumu, şu anda.",'
        ' "parameters": {"type": "object"}}'
    )
    call = ToolCall("call-1", "hava", {"şehir": "İzmir", "都市": "東京"})

    assert prompt_tokens(messages, [tool]) - prompt_tokens(messages) == tokens_in(as_it_is)
    assert call_tokens(call) == tokens_in("hava") + tokens_in('{"şehir": "İzmir", "都市": "東京"}')
    # Half a pair in a call's name or its arguments, as a model's server may send one.
    assert call_tokens(ToolCall("c", "look\ud800up", {"q": "\udfff"})) > 0
