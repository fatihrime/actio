"""The neutral chat format's own rules."""

from collections.abc import Callable

import pytest

from actio_llm import (
    ChatRequest,
    Finish,
    FinishReason,
    MustCall,
    Timings,
    ToolCall,
    ToolSpec,
    Usage,
    User,
)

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


def test_speed_is_output_tokens_over_generation_time() -> None:
    usage = Usage(input_tokens=100, output_tokens=50)
    timed = Timings(load_ms=0, prompt_ms=20, generation_ms=2_000, total_ms=2_020)

    assert Finish(FinishReason.STOP, usage, timed).tokens_per_second == 25.0


def test_speed_is_unknown_without_a_generation_time() -> None:
    usage = Usage(input_tokens=100, output_tokens=50)
    instant = Timings(load_ms=0, prompt_ms=0, generation_ms=0, total_ms=0)

    assert Finish(FinishReason.STOP, usage).tokens_per_second is None  # a hosted provider
    assert Finish(FinishReason.STOP, usage, instant).tokens_per_second is None
