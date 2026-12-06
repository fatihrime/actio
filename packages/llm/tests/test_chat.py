"""The neutral chat format's own rules."""

from collections.abc import Callable

import pytest

from actio_llm import (
    Assistant,
    ChatRequest,
    Finish,
    FinishReason,
    Message,
    MustCall,
    System,
    Timings,
    ToolCall,
    ToolResult,
    ToolSpec,
    Usage,
    User,
)
from actio_llm.chat import as_sent

HELLO = [User("hello")]
TOOL = ToolSpec("lookup", "Look something up.", {"type": "object"})
OTHER = ToolSpec("required", "A tool may be called so.", {"type": "object"})


@pytest.mark.parametrize(
    ("make", "error"),
    [
        (lambda: ChatRequest(model="", messages=HELLO), "needs a model"),
        (lambda: ChatRequest(model="m", messages=[]), "at least one message"),
        (lambda: ChatRequest(model="m", messages=HELLO, max_output_tokens=0), "max_output_tokens"),
        (lambda: ChatRequest(model="m", messages=HELLO, context_window=-1), "context_window"),
        (lambda: ChatRequest(model="m", messages=HELLO, tools=[TOOL, TOOL]), "unique"),
        (
            lambda: ChatRequest(model="m", messages=HELLO, must_call=MustCall()),
            "only of a request that offers tools",
        ),
        (
            lambda: ChatRequest(model="m", messages=HELLO, tools=[TOOL], must_call=MustCall("x")),
            "isn't one of the request's",
        ),
    ],
)
def test_rejects_requests_that_make_no_sense(make: Callable[[], ChatRequest], error: str) -> None:
    with pytest.raises(ValueError, match=error):
        make()


@pytest.mark.parametrize("must_call", [None, MustCall(), MustCall("lookup"), MustCall("required")])
def test_a_call_may_be_required_of_any_tool_offered_or_of_one_by_its_name(
    must_call: MustCall | None,
) -> None:
    """A tool may be called `required` itself: the one named is a member of its own, apart
    from whether any is."""
    request = ChatRequest(model="m", messages=HELLO, tools=[TOOL, OTHER], must_call=must_call)

    assert request.must_call == must_call


def test_a_call_has_no_signature_unless_its_server_gave_one_and_is_told_apart_by_it() -> None:
    """A call made as before has none; one that differs from another in its signature
    alone is another call, so that what a server gave is never taken for nothing."""
    call = ToolCall("call_1", "lookup", {"sku": "VC42"})
    signed = ToolCall("call_1", "lookup", {"sku": "VC42"}, "c2lnbmF0dXJl")

    assert call.signature == ""
    assert signed.signature == "c2lnbmF0dXJl"
    assert call != signed
    assert signed == ToolCall("call_1", "lookup", {"sku": "VC42"}, signature="c2lnbmF0dXJl")
    assert signed != ToolCall("call_1", "lookup", {"sku": "VC42"}, "c2ln")


QUESTION = User("The capital of France?")
ANSWER = Assistant("Paris.")
LAST = User("And of Italy?")
CALLED = Assistant(
    "Let me look.",
    tool_calls=(
        ToolCall("call_1", "lookup", {"city": "Rome"}, "Q2lj"),
        ToolCall("call_2", "lookup", {"city": "Milan"}),
    ),
    reasoning="Two looks.",
)
ROME = ToolResult("call_1", "lookup", "The capital.")
MILAN = ToolResult("call_2", "lookup", "Not the capital.")

AS_SENT: dict[str, tuple[list[Message], list[Message]]] = {
    "no instructions": ([QUESTION, ANSWER, LAST], [QUESTION, ANSWER, LAST]),
    "one, first": (
        [System("End with KIWI."), QUESTION, ANSWER, LAST],
        [System("End with KIWI."), QUESTION, ANSWER, LAST],
    ),
    "one in the middle": (
        [QUESTION, ANSWER, System("Begin with BANANA."), LAST],
        [System("Begin with BANANA."), QUESTION, ANSWER, LAST],
    ),
    "one after the last question": (
        [QUESTION, ANSWER, LAST, System("Write 42.")],
        [System("Write 42."), QUESTION, ANSWER, LAST],
    ),
    "two": (
        [System("End with KIWI."), QUESTION, ANSWER, System("Begin with BANANA."), LAST],
        [System("End with KIWI.\n\nBegin with BANANA."), QUESTION, ANSWER, LAST],
    ),
    "three, before, in the middle and after": (
        [
            System("End with KIWI."),
            QUESTION,
            ANSWER,
            System("Begin with BANANA."),
            LAST,
            System("Write 42."),
        ],
        [System("End with KIWI.\n\nBegin with BANANA.\n\nWrite 42."), QUESTION, ANSWER, LAST],
    ),
    "each as it is, its own white space kept": (
        [System(" End with KIWI.\n"), QUESTION, System("\tBegin with BANANA.")],
        [System(" End with KIWI.\n\n\n\tBegin with BANANA."), QUESTION],
    ),
    "a blank one among others left out": (
        [
            System("End with KIWI."),
            QUESTION,
            System(" \n\t"),
            System(""),
            LAST,
            System("Write 42."),
        ],
        [System("End with KIWI.\n\nWrite 42."), QUESTION, LAST],
    ),
    "a blank one first, before another": (
        [System("  "), QUESTION, System("Write 42.")],
        [System("Write 42."), QUESTION],
    ),
    "all blank: the first alone, as it is": (
        [System(" \n"), QUESTION, System(""), LAST, System("\t")],
        [System(" \n"), QUESTION, LAST],
    ),
    "one blank alone, as it is": ([System(""), QUESTION], [System(""), QUESTION]),
    "an answer's calls and their results between two": (
        [System("End with KIWI."), QUESTION, CALLED, System("Begin with BANANA."), ROME, MILAN],
        [System("End with KIWI.\n\nBegin with BANANA."), QUESTION, CALLED, ROME, MILAN],
    ),
}


@pytest.mark.parametrize("case", AS_SENT)
def test_a_requests_instructions_are_sent_as_one_first_and_the_rest_in_its_order(
    case: str,
) -> None:
    """Every `System`, wherever it stands, in one, before the conversation: their
    contents in their order, each as it is, a blank line between two, and one of white
    space alone left out beside another. Every other message after it, in its order, with
    every member: an answer's thought, its calls with their ids, arguments and
    signatures, and their results (ADR 0047)."""
    messages, sent = AS_SENT[case]

    assert as_sent(messages) == sent


def test_the_messages_handed_in_are_left_as_they_were() -> None:
    """New messages: the request's own are those a guess counts, and those another model
    of its chain is asked with."""
    messages: list[Message] = [
        System("End with KIWI."),
        QUESTION,
        CALLED,
        System("Write 42."),
        ROME,
        LAST,
    ]
    before = list(messages)

    sent = as_sent(messages)

    assert messages == before
    assert sent is not messages
    assert as_sent(sent) == sent
    plain: list[Message] = [QUESTION, ANSWER]
    assert as_sent(plain) is not plain


def test_speed_is_output_tokens_over_generation_time() -> None:
    usage = Usage(input_tokens=100, output_tokens=50)
    timed = Timings(load_ms=0, prompt_ms=20, generation_ms=2_000, total_ms=2_020)

    assert Finish(FinishReason.STOP, usage, timed).tokens_per_second == 25.0


def test_speed_is_unknown_without_a_generation_time() -> None:
    usage = Usage(input_tokens=100, output_tokens=50)
    instant = Timings(load_ms=0, prompt_ms=0, generation_ms=0, total_ms=0)

    assert Finish(FinishReason.STOP, usage).tokens_per_second is None  # a hosted provider
    assert Finish(FinishReason.STOP, usage, instant).tokens_per_second is None
