"""The guess at a text's tokens: its three rules, and what it adds for a whole prompt.

How close the guess comes to a real tokenizer can't be shown here: `test_ollama_live.py`
compares it with a server's own count.
"""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from actio_llm import Assistant, Message, System, ToolCall, ToolResult, ToolSpec, User
from actio_llm.estimate import PER_MESSAGE, PER_PROMPT, call_tokens, prompt_tokens, tokens_in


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


def test_a_calls_signature_adds_nothing_to_the_guess() -> None:
    """What a model's server gave with a call goes back with it, and is counted by
    nobody here: written or sent back, a call counts as its name and arguments alone."""
    call = ToolCall("call-1", "lookup", {"sku": "VC42"})
    signed = ToolCall("call-1", "lookup", {"sku": "VC42"}, "Q2lj" * 176)
    looped: list[Message] = [User("Is it in stock?"), Assistant(tool_calls=(call,))]
    looped_signed: list[Message] = [User("Is it in stock?"), Assistant(tool_calls=(signed,))]

    assert call_tokens(signed) == call_tokens(call)
    assert prompt_tokens(looped_signed) == prompt_tokens(looped)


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
