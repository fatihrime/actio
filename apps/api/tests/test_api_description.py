"""The API's description of itself (OpenAPI), kept as a file the web app builds on.

`apps/api/openapi.json` is what `GET /api/openapi.json` answers, recorded. The web app's
types are generated from that file (`apps/web/lib/api/schema.d.ts`), and one of its
tests fails when they no longer match it. So the two sides can't drift apart silently:

- change a route or a schema, and the comparison here fails;
- record the file again, and the web app's test fails until its types are generated
  again, after which the TypeScript compiler points at every call that no longer fits.

To record both again, after a change to the API that is meant:

    make openapi

and review the difference in the files.
"""

import importlib
import inspect
import json
import os
import pkgutil
import uuid
from pathlib import Path
from typing import Any

import httpx
import pytest
from pydantic import BaseModel

import actio.api
from actio.api.described import Described

pytestmark = pytest.mark.anyio

RECORDED = Path(__file__).parents[1] / "openapi.json"
RECORD = os.environ.get("ACTIO_RECORD_OPENAPI") == "1"

PROBLEM = {"$ref": "#/components/schemas/Problem"}
OPENAIS = {"$ref": "#/components/schemas/OpenAIErrorResponse"}
ANTHROPICS = {"$ref": "#/components/schemas/AnthropicErrorResponse"}
METHODS = {"get", "put", "post", "delete", "patch"}


@pytest.fixture
async def description(client: httpx.AsyncClient) -> dict[str, Any]:
    response = await client.get("/api/openapi.json")
    assert response.status_code == 200
    document: dict[str, Any] = response.json()
    return document


def operations(description: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Every operation, under a name such as `POST /api/session`."""
    return {
        f"{method.upper()} {path}": operation
        for path, methods in description["paths"].items()
        for method, operation in methods.items()
        if method in METHODS
    }


async def test_the_description_is_the_recorded_one(description: dict[str, Any]) -> None:
    produced = json.dumps(description, indent=2, ensure_ascii=False) + "\n"

    if RECORD:
        RECORDED.write_text(produced)
        return
    assert RECORDED.exists(), f"{RECORDED} is missing. Record it: make openapi"
    assert produced == RECORDED.read_text(), (
        f"The API no longer matches {RECORDED.name}. If the change is meant, record "
        "the file and the web app's types again: make openapi"
    )


async def test_operations_are_named_after_their_routes(description: dict[str, Any]) -> None:
    names = {name: operation["operationId"] for name, operation in operations(description).items()}

    assert names["POST /api/session/guest"] == "start_guest_session"
    assert names["POST /api/conversations/{conversation_id}/turns"] == "start_turn"
    assert names["GET /api/models"] == "list_models"
    assert names["GET /api/usage"] == "get_usage"
    assert len(set(names.values())) == len(names)


async def test_a_member_is_described_by_the_words_under_it(description: dict[str, Any]) -> None:
    """What a member means is written under it in the code, and that is what the
    description says of it (`actio.api.described`): for a member of an answer, of a
    request's body, and of a part of one."""
    schemas = description["components"]["schemas"]

    of_an_answer = schemas["TurnOut"]["properties"]["context_tokens"]["description"]
    assert of_an_answer.startswith(
        "About how many tokens of the context window of the model that answered"
    )
    # As it is written, on its lines, without the code's indentation.
    assert "\n " not in of_an_answer
    of_a_body = schemas["TurnRequest"]["properties"]["answer_to"]["description"]
    assert of_a_body == "Instead of `message`: a question that is already there, to answer again."
    of_a_part = schemas["NewMessage"]["properties"]["id"]["description"]
    assert of_a_part.startswith("Chosen by the sender.")


def test_every_model_of_the_api_is_a_described_one() -> None:
    """A model that isn't keeps what its members mean from whoever reads the API's
    description. Every model defined in `actio.api` is looked at, whether a route uses
    it by itself or as a part of another."""
    models: dict[str, type[BaseModel]] = {}
    for found in pkgutil.iter_modules(actio.api.__path__):
        module = importlib.import_module(f"actio.api.{found.name}")
        for name, made in inspect.getmembers(module, inspect.isclass):
            if made.__module__ == module.__name__ and issubclass(made, BaseModel):
                models[f"{found.name}.{name}"] = made
    del models["described.Described"]

    assert len(models) >= 20
    assert {name for name, made in models.items() if not issubclass(made, Described)} == set()


async def test_every_error_is_described_as_a_problem_document_or_on_the_gateway_as_openais(
    description: dict[str, Any],
) -> None:
    """Under `/v1/` every error is OpenAI's, as the gateway answers it (ADR 0034), a
    body's refusal among them, which is a 400 there (ADR 0035); and on its messages'
    paths Anthropic's (ADR 0043)."""
    # /api/readyz answers 503 with its own report of what is missing.
    own_body = {("GET /api/readyz", "503")}
    errors = {
        (name, status): response
        for name, operation in operations(description).items()
        for status, response in operation["responses"].items()
        if status[0] in "45" and (name, status) not in own_body
    }
    on_the_messages = {
        where
        for where in errors
        if (path := where[0].split(" ")[1]) == "/v1/messages" or path.startswith("/v1/messages/")
    }
    on_the_gateway = {
        where for where in errors if where[0].split(" ")[1].startswith("/v1/")
    } - on_the_messages

    assert len(errors) > 10
    assert on_the_messages == {
        *(
            ("POST /v1/messages/count_tokens", status)
            for status in ("400", "401", "403", "404", "503")
        ),
        *(
            ("POST /v1/messages", status)
            for status in ("400", "401", "403", "404", "429", "502", "503", "504")
        ),
    }
    assert on_the_gateway == {
        ("GET /v1/models", "401"),
        ("GET /v1/models", "403"),
        ("GET /v1/models/{model}", "401"),
        ("GET /v1/models/{model}", "403"),
        ("GET /v1/models/{model}", "404"),
        *(
            (route, status)
            for route in ("POST /v1/chat/completions", "POST /v1/responses")
            for status in ("400", "401", "403", "404", "429", "502", "503", "504")
        ),
    }
    for where, response in errors.items():
        if where in on_the_messages:
            assert response["content"] == {"application/json": {"schema": ANTHROPICS}}, where
        elif where in on_the_gateway:
            assert response["content"] == {"application/json": {"schema": OPENAIS}}, where
        else:
            assert response["content"] == {"application/problem+json": {"schema": PROBLEM}}, where
        assert response["description"], where


async def test_the_count_of_a_requests_tokens_is_described_in_anthropics_form(
    description: dict[str, Any],
) -> None:
    """Its body and its answer, and Anthropic's error, each with every member described;
    the answer as a guess, never a tokenizer's count; and its 400 says that the words
    say where (ADR 0043)."""
    schemas = description["components"]["schemas"]
    count = operations(description)["POST /v1/messages/count_tokens"]
    ok = count["responses"]["200"]["content"]["application/json"]["schema"]
    asked = count["requestBody"]["content"]["application/json"]["schema"]

    assert ok == {"$ref": "#/components/schemas/AnthropicTokensCount"}
    assert asked == {"$ref": "#/components/schemas/AnthropicCountTokensRequest"}
    assert set(count["responses"]) == {"200", "400", "401", "403", "404", "503"}
    assert "says where" in count["responses"]["400"]["description"]
    assert schemas["AnthropicTokensCount"]["required"] == ["input_tokens"]
    assert "guess" in schemas["AnthropicTokensCount"]["properties"]["input_tokens"]["description"]
    # The request's id, which every error with a status says beside its kind and words
    # (ADR 0050).
    assert set(schemas["AnthropicErrorResponse"]["required"]) == {"type", "error", "request_id"}
    assert schemas["AnthropicErrorResponse"]["properties"]["request_id"]["type"] == "string"
    assert set(schemas["AnthropicError"]["required"]) == {"type", "message"}
    for name in (
        "AnthropicTokensCount",
        "AnthropicCountTokensRequest",
        "AnthropicMessage",
        "AnthropicContentBlock",
        "AnthropicErrorResponse",
        "AnthropicError",
    ):
        assert schemas[name]["description"], name
        for member, about in schemas[name]["properties"].items():
            if name == "AnthropicErrorResponse" and member == "error":
                continue  # a reference alone: its schema says what it is
            assert about.get("description"), f"{name}.{member}"


async def test_a_message_is_described_in_anthropics_form(description: dict[str, Any]) -> None:
    """Its body and its answer, each with every member described, and its blocks as one
    of two kinds by their `type`; its errors' descriptions in Anthropic's words, which
    have no `code` and no `param`; and its 429 says that a key's chat completions are
    counted with its messages (ADR 0044)."""
    schemas = description["components"]["schemas"]
    message = operations(description)["POST /v1/messages"]
    ok = message["responses"]["200"]["content"]["application/json"]["schema"]
    asked = message["requestBody"]["content"]["application/json"]["schema"]

    assert ok == {"$ref": "#/components/schemas/AnthropicMessageResponse"}
    assert asked == {"$ref": "#/components/schemas/AnthropicCreateMessageRequest"}
    assert set(message["responses"]) == {
        "200",
        "400",
        "401",
        "403",
        "404",
        "429",
        "502",
        "503",
        "504",
    }
    for status, response in message["responses"].items():
        assert response["description"], status
        assert "`code`" not in response["description"], status
        assert "`param`" not in response["description"], status
    said = message["responses"]["429"]["description"]
    assert "messages a minute, its chat completions and responses counted with them" in said
    assert "`x-should-retry` says `false`" in said
    for name in (
        "AnthropicCreateMessageRequest",
        "AnthropicThinking",
        "AnthropicOutputConfig",
        "AnthropicMessageResponse",
        "AnthropicTextBlock",
        "AnthropicThinkingBlock",
        "AnthropicUsage",
    ):
        assert schemas[name]["description"], name
        for member, about in schemas[name]["properties"].items():
            if name == "AnthropicMessageResponse" and member == "usage":
                continue  # a reference alone: its schema says what it is
            assert about.get("description"), f"{name}.{member}"
    answer = schemas["AnthropicMessageResponse"]
    assert list(answer["properties"]) == [
        "id",
        "type",
        "role",
        "model",
        "content",
        "stop_reason",
        "stop_sequence",
        "usage",
    ]
    assert answer["properties"]["stop_sequence"]["type"] == "null"
    assert "`end_turn`" in answer["properties"]["stop_sequence"]["description"]
    assert answer["properties"]["content"]["items"]["discriminator"]["propertyName"] == "type"
    assert set(schemas["AnthropicStopReason"]["enum"]) == {
        "end_turn",
        "max_tokens",
        "model_context_window_exceeded",
        "refusal",
        "tool_use",
    }
    asked_members = schemas["AnthropicCreateMessageRequest"]["properties"]
    assert "max_tokens" not in schemas["AnthropicCreateMessageRequest"].get("required", [])
    assert asked_members["stop_sequences"]["anyOf"][0]["maxItems"] == 4
    assert schemas["AnthropicThinking"]["properties"]["type"]["enum"] == [
        "enabled",
        "adaptive",
        "between_tools",
        "disabled",
    ]


STREAM_EVENTS = {
    "message_start": "AnthropicMessageStartEvent",
    "content_block_start": "AnthropicContentBlockStartEvent",
    "content_block_delta": "AnthropicContentBlockDeltaEvent",
    "content_block_stop": "AnthropicContentBlockStopEvent",
    "message_delta": "AnthropicMessageDeltaEvent",
    "message_stop": "AnthropicMessageStopEvent",
    "error": "AnthropicErrorEvent",
}
"""A streamed message's events, by their `type`, each with its schema's name: the error a
model of its own, without the request's id that a status's error has (ADR 0050)."""


async def test_a_message_is_described_whole_and_streamed(description: dict[str, Any]) -> None:
    """Its 200 is the whole message as JSON, or with `stream: true` the server-sent events
    of a stream, each any of its seven events by its `type`: that schema is there, though
    no route answers with it as its model, and every member of each event, and of what
    one is made of, is described; `message_start`'s tokens as a guess. The chunk of a
    chat completion's stream is there beside it, as it was (ADR 0045)."""
    ok = operations(description)["POST /v1/messages"]["responses"]["200"]
    schemas = description["components"]["schemas"]

    assert ok["content"] == {
        "application/json": {"schema": {"$ref": "#/components/schemas/AnthropicMessageResponse"}},
        "text/event-stream": {"schema": {"$ref": "#/components/schemas/AnthropicStreamEvent"}},
    }
    assert "stream: true" in ok["description"]
    event = schemas["AnthropicStreamEvent"]
    assert event["description"]
    assert event["discriminator"] == {
        "mapping": {kind: f"#/components/schemas/{name}" for kind, name in STREAM_EVENTS.items()},
        "propertyName": "type",
    }
    assert set(schemas["AnthropicErrorEvent"]["properties"]) == {"type", "error"}
    assert schemas["AnthropicErrorEvent"]["description"]
    for name in (
        *(name for name in STREAM_EVENTS.values() if name != "AnthropicErrorEvent"),
        "AnthropicMessageBegun",
        "AnthropicStartUsage",
        "AnthropicMessageDelta",
        "AnthropicThinkingDelta",
        "AnthropicTextDelta",
    ):
        assert schemas[name]["description"], name
        for member, about in schemas[name]["properties"].items():
            assert about.get("description"), f"{name}.{member}"
    assert "guess" in schemas["AnthropicStartUsage"]["properties"]["input_tokens"]["description"]
    assert "ChatCompletionChunk" in schemas
    asked = schemas["AnthropicCreateMessageRequest"]["properties"]
    assert "Refused" not in asked["stream"]["description"]


async def test_a_chat_completion_is_described_whole_and_streamed(
    description: dict[str, Any],
) -> None:
    """Its 200 is the whole answer as JSON, or with `stream: true` the server-sent events
    of a stream, each a chunk: the chunk's schema is there, though no route answers with
    one as its model, and every member of it, and of what it is made of, is described
    (ADR 0036)."""
    ok = operations(description)["POST /v1/chat/completions"]["responses"]["200"]
    schemas = description["components"]["schemas"]

    assert ok["content"] == {
        "application/json": {"schema": {"$ref": "#/components/schemas/ChatCompletion"}},
        "text/event-stream": {"schema": {"$ref": "#/components/schemas/ChatCompletionChunk"}},
    }
    assert "stream: true" in ok["description"]
    for name in (
        "ChatCompletionChunk",
        "ChatCompletionChunkChoice",
        "ChatCompletionChunkDelta",
        "ChatCompletionStreamOptions",
    ):
        assert schemas[name]["description"], name
        for member, about in schemas[name]["properties"].items():
            assert about.get("description"), f"{name}.{member}"
    asked = schemas["ChatCompletionRequest"]["properties"]
    assert asked["stream_options"]["description"]
    assert "Refused" not in asked["stream"]["description"]


RESPONSE_EVENTS = {
    **dict.fromkeys(
        (
            "response.created",
            "response.in_progress",
            "response.completed",
            "response.incomplete",
            "response.failed",
        ),
        "OpenAIResponseLifecycleEvent",
    ),
    **dict.fromkeys(
        ("response.output_item.added", "response.output_item.done"),
        "OpenAIResponseOutputItemEvent",
    ),
    **dict.fromkeys(
        ("response.content_part.added", "response.content_part.done"),
        "OpenAIResponseContentPartEvent",
    ),
    "response.output_text.delta": "OpenAIResponseTextDeltaEvent",
    "response.output_text.done": "OpenAIResponseTextDoneEvent",
    "response.reasoning_text.delta": "OpenAIResponseReasoningTextDeltaEvent",
    "response.reasoning_text.done": "OpenAIResponseReasoningTextDoneEvent",
    "response.function_call_arguments.delta": "OpenAIResponseFunctionCallArgumentsDeltaEvent",
    "response.function_call_arguments.done": "OpenAIResponseFunctionCallArgumentsDoneEvent",
}
"""A streamed response's events, by their `type`, each with its schema's name: the events
of one shape share one, as the response's at its start and at its end do (ADR 0052)."""


async def test_a_response_is_described_whole_and_streamed(description: dict[str, Any]) -> None:
    """Its body and its answer, each with every member described; its 200 the whole
    response as JSON, or with `stream: true` the server-sent events of a stream, each any
    of its events by its `type`, a schema that is there though no route answers with it
    as its model; every member of the response written each time; and its 429 says that a
    key's chat completions and messages are counted with its responses (ADR 0052)."""
    schemas = description["components"]["schemas"]
    response = operations(description)["POST /v1/responses"]
    ok = response["responses"]["200"]
    asked = response["requestBody"]["content"]["application/json"]["schema"]

    assert ok["content"] == {
        "application/json": {"schema": {"$ref": "#/components/schemas/OpenAIResponse"}},
        "text/event-stream": {"schema": {"$ref": "#/components/schemas/OpenAIResponseStreamEvent"}},
    }
    assert "stream: true" in ok["description"]
    assert asked == {"$ref": "#/components/schemas/OpenAIResponseCreateRequest"}
    assert set(response["responses"]) == {
        "200",
        "400",
        "401",
        "403",
        "404",
        "429",
        "502",
        "503",
        "504",
    }
    said = response["responses"]["429"]["description"]
    assert "responses a minute, its chat completions and messages counted with them" in said
    assert "`param` names where" in response["responses"]["400"]["description"]
    event = schemas["OpenAIResponseStreamEvent"]
    assert event["description"]
    assert event["discriminator"] == {
        "mapping": {kind: f"#/components/schemas/{name}" for kind, name in RESPONSE_EVENTS.items()},
        "propertyName": "type",
    }
    answer = schemas["OpenAIResponse"]
    assert list(answer["properties"]) == [
        "id",
        "object",
        "created_at",
        "status",
        "error",
        "incomplete_details",
        "model",
        "output",
        "parallel_tool_calls",
        "tool_choice",
        "tools",
        "usage",
    ]
    assert set(answer["required"]) == set(answer["properties"])
    described = {name for name in schemas if name.startswith("OpenAIResponse")}
    assert len(described) > 30
    for name in sorted(described - {"OpenAIResponseStreamEvent"}):
        assert schemas[name]["description"], name
        for member, about in schemas[name]["properties"].items():
            if set(about) == {"$ref"}:
                continue  # a reference alone: its schema says what it is
            assert about.get("description"), f"{name}.{member}"
    assert "OpenAIResponseCreateRequest" in described
    assert (
        "Refused"
        not in schemas["OpenAIResponseCreateRequest"]["properties"]["stream"]["description"]
    )


async def test_the_tools_of_a_chat_completion_and_their_calls_are_described(
    description: dict[str, Any],
) -> None:
    """Every model a program's tools are taken in, and a model's calls of them answered
    in, whole and streamed, and every member of each; an earlier call's arguments as the
    text they are sent as; and the route's 400 and 502 say what of them is refused, and a
    call not made as required (ADR 0037)."""
    schemas = description["components"]["schemas"]
    responses = operations(description)["POST /v1/chat/completions"]["responses"]

    for name in (
        "ChatCompletionTool",
        "ChatCompletionToolFunction",
        "ChatCompletionNamedToolChoice",
        "ChatCompletionNamedToolChoiceFunction",
        "ChatCompletionRequestToolCall",
        "ChatCompletionRequestToolCallFunction",
        "ChatCompletionMessageToolCall",
        "ChatCompletionToolCallFunction",
        "ChatCompletionChunkToolCall",
    ):
        assert schemas[name]["description"], name
        for member, about in schemas[name]["properties"].items():
            assert about.get("description"), f"{name}.{member}"
    asked = schemas["ChatCompletionRequest"]["properties"]
    for member in ("tools", "tool_choice", "parallel_tool_calls", "functions"):
        assert "yet" not in asked[member]["description"], member
    message = schemas["ChatCompletionRequestMessage"]["properties"]
    assert message["tool_call_id"]["description"]
    arguments = schemas["ChatCompletionRequestToolCallFunction"]["properties"]["arguments"]
    assert arguments["type"] == "string"
    assert schemas["ChatCompletionMessage"]["properties"]["tool_calls"]["description"]
    assert schemas["ChatCompletionChunkDelta"]["properties"]["tool_calls"]["description"]
    assert "tool_calls" in schemas["CompletionFinishReason"]["enum"]
    assert "a tool that isn't a function" in responses["400"]["description"]
    assert "can't call them" in responses["400"]["description"]
    assert "`tool_choice`" in responses["502"]["description"]
    # Counted all the same, which an SDK is told not to try again by itself: a call by a
    # model offered none too.
    assert "counted all the same" in responses["502"]["description"]
    # The clause of what is counted, not the sentence before it of what fails so.
    assert (
        "and for one in which it called a tool though none was offered to it"
        in responses["502"]["description"]
    )
    assert "`x-should-retry` says `false`" in responses["502"]["description"]


async def test_the_tools_of_a_message_and_their_calls_are_described(
    description: dict[str, Any],
) -> None:
    """Every model a program's tools are taken in on the messages' paths, an earlier
    answer's calls and their results, and a model's calls answered in, whole and
    streamed, and every member of each; a call's block in an answer and a stream's delta
    of its input among the kinds by their `type`, its signature left out when there is
    none, and so never required; and the routes' 400 and 502 say what of them is refused,
    and a call not made as required, in words that name no `param` (ADR 0046)."""
    schemas = description["components"]["schemas"]
    ops = operations(description)

    for name in (
        "AnthropicTool",
        "AnthropicOtherTool",
        "AnthropicToolChoice",
        "AnthropicRequestToolUseBlock",
        "AnthropicRequestToolResultBlock",
        "AnthropicToolUseBlock",
        "AnthropicInputJsonDelta",
    ):
        assert schemas[name]["description"], name
        for member, about in schemas[name]["properties"].items():
            assert about.get("description"), f"{name}.{member}"
    for request in ("AnthropicCreateMessageRequest", "AnthropicCountTokensRequest"):
        asked = schemas[request]["properties"]
        assert "Refused" not in asked["tools"]["description"], request
        assert asked["tool_choice"]["description"], request
    answered = schemas["AnthropicToolUseBlock"]
    assert list(answered["properties"]) == ["type", "id", "name", "input", "extra_content"]
    assert "extra_content" not in answered["required"]
    content = schemas["AnthropicMessageResponse"]["properties"]["content"]["items"]
    assert content["discriminator"]["mapping"]["tool_use"] == (
        "#/components/schemas/AnthropicToolUseBlock"
    )
    delta = schemas["AnthropicContentBlockDeltaEvent"]["properties"]["delta"]
    assert delta["discriminator"]["mapping"]["input_json_delta"] == (
        "#/components/schemas/AnthropicInputJsonDelta"
    )
    for name in ("POST /v1/messages", "POST /v1/messages/count_tokens"):
        refused = ops[name]["responses"]["400"]["description"]
        assert "a tool of another type than `custom`" in refused, name
        assert "a tool's result after text" in refused, name
    message = ops["POST /v1/messages"]
    assert "can't call them" in message["responses"]["400"]["description"]
    failed = message["responses"]["502"]["description"]
    assert "`tool_choice`" in failed
    assert "counted all the same" in failed
    assert "`x-should-retry` says `false`" in failed
    assert "no tools" not in message["description"].lower()


async def test_a_chat_completions_429_says_a_keys_pace_beside_the_other_two(
    description: dict[str, Any],
) -> None:
    """The three refusals for how much or how often, each by its `code` (ADR 0039)."""
    responses = operations(description)["POST /v1/chat/completions"]["responses"]
    said = responses["429"]["description"]

    assert "asks faster than the plan of its account allows" in said
    assert "chat completions a minute" in said
    assert "`insufficient_quota`" in said
    assert "limits of its models' providers" in said


async def test_each_forms_answers_say_a_keys_pace_in_the_forms_own_headers(
    description: dict[str, Any],
) -> None:
    """The 200 of each route names its form's three headers of a pace of requests, and
    none of the other form's; its 429 says the pace's wait in milliseconds too, and its
    tokens left, none (ADR 0048)."""
    ops = operations(description)
    own = {
        "POST /v1/chat/completions": (
            [f"x-ratelimit-{name}-requests" for name in ("limit", "remaining", "reset")],
            "anthropic-",
        ),
        "POST /v1/messages": (
            [f"anthropic-ratelimit-requests-{name}" for name in ("limit", "remaining", "reset")],
            "x-ratelimit-",
        ),
        "POST /v1/responses": (
            [f"x-ratelimit-{name}-requests" for name in ("limit", "remaining", "reset")],
            "anthropic-",
        ),
    }

    for route, (names, others) in own.items():
        answered = ops[route]["responses"]["200"]["description"]
        refused = ops[route]["responses"]["429"]["description"]
        for name in names:
            assert f"`{name}`" in answered, (route, name)
        assert others not in answered, route
        assert "`retry-after-ms` the same in milliseconds" in refused, route
        assert f"`{names[1]}` 0" in refused, route
        assert others not in refused, route


async def test_both_forms_answers_say_the_accounts_usage_by_the_same_names(
    description: dict[str, Any],
) -> None:
    """The 200 of each route names the seven headers of the account's usage, the same in
    either form; its 429 names the six of the windows, which a usage limit's refusal
    says, and not the cost, which it doesn't (ADR 0049)."""
    ops = operations(description)
    windows = [
        f"x-usage-{window}-{name}"
        for window in ("session", "week")
        for name in ("limit", "remaining", "reset")
    ]

    for route in ("POST /v1/chat/completions", "POST /v1/messages", "POST /v1/responses"):
        answered = ops[route]["responses"]["200"]["description"]
        refused = ops[route]["responses"]["429"]["description"]
        for name in [*windows, "x-usage-cost"]:
            assert f"`{name}`" in answered, (route, name)
        for name in windows:
            assert f"`{name}`" in refused, (route, name)
        assert "x-usage-cost" not in refused, route


async def test_a_chat_completions_429_says_a_keys_answers_at_once_beside_the_other_three(
    description: dict[str, Any],
) -> None:
    """The fourth refusal for how much or how often, and the one with no wait said
    (ADR 0040), after the pace, as the route asks them."""
    responses = operations(description)["POST /v1/chat/completions"]["responses"]
    said = responses["429"]["description"]

    under_way = said.index("as many chat completions under way as the plan of its account")
    assert said.index("asks faster than the plan of its account allows") < under_way
    assert under_way < said.index("`insufficient_quota`")
    assert "there is no `Retry-After`, since nobody knows when an answer ends" in said
    assert "chat completions under way" in responses["503"]["description"]


async def test_a_calls_thought_signature_is_described_where_it_is_given_and_sent_back(
    description: dict[str, Any],
) -> None:
    """Beside a call, after its function, whole and streamed, and in an earlier answer's
    call sent back: every model it is given and taken in, and every member of each, is
    described (ADR 0038). Given, the member is left out when there is none, and so is
    never required."""
    schemas = description["components"]["schemas"]

    for name in (
        "ChatCompletionToolCallExtraContent",
        "ChatCompletionToolCallGoogle",
        "ChatCompletionRequestToolCallExtraContent",
        "ChatCompletionRequestToolCallGoogle",
    ):
        assert schemas[name]["description"], name
        for member, about in schemas[name]["properties"].items():
            assert about.get("description"), f"{name}.{member}"
    for name in (
        "ChatCompletionMessageToolCall",
        "ChatCompletionChunkToolCall",
        "ChatCompletionRequestToolCall",
    ):
        members = schemas[name]["properties"]
        assert list(members)[-1] == "extra_content", name
        assert members["extra_content"]["description"], name
        assert "extra_content" not in schemas[name].get("required", []), name
    given = schemas["ChatCompletionToolCallGoogle"]
    assert given["required"] == ["thought_signature"]


async def test_what_a_key_spent_is_in_every_answer_that_says_a_key(
    description: dict[str, Any],
) -> None:
    """A key in a list, one just made and the one a request carries each say it, always,
    and both of its members are described (ADR 0041)."""
    schemas = description["components"]["schemas"]
    ops = operations(description)
    answered_with = {
        name: ops[name]["responses"][status]["content"]["application/json"]["schema"]["$ref"]
        for name, status in (
            ("GET /api/keys", "200"),
            ("POST /api/keys", "201"),
            ("GET /api/key", "200"),
        )
    }

    assert answered_with == {
        "GET /api/keys": "#/components/schemas/KeyList",
        "POST /api/keys": "#/components/schemas/NewKey",
        "GET /api/key": "#/components/schemas/KeyInUse",
    }
    assert schemas["KeyList"]["properties"]["keys"]["items"] == {
        "$ref": "#/components/schemas/KeyOut"
    }
    for name in ("KeyOut", "NewKey", "KeyInUse"):
        spent = schemas[name]["properties"]["spent"]
        assert spent["$ref"] == "#/components/schemas/KeySpent", name
        assert spent["description"], name
        assert "spent" in schemas[name]["required"], name
    members = schemas["KeySpent"]["properties"]
    assert set(members) == set(schemas["KeySpent"]["required"]) == {"credits", "requests"}
    for member, about in members.items():
        assert about["type"] == "integer", member
        assert about["description"], member


async def test_the_list_of_keys_says_the_revoked_ones_apart(description: dict[str, Any]) -> None:
    """Beside the keys that count, always, both members required: the revoked keys, each
    a key as the list says one, with what it spent and when it was revoked, and whether
    there are more (ADR 0042). Every member of a revoked key is described but
    `created_at`, which says itself there as in a key of the list."""
    schemas = description["components"]["schemas"]
    listed = schemas["KeyList"]
    revoked = schemas["RevokedKey"]

    assert set(listed["required"]) == {"keys", "at_most", "revoked", "more_revoked"}
    assert listed["properties"]["revoked"]["type"] == "array"
    assert listed["properties"]["revoked"]["items"] == {"$ref": "#/components/schemas/RevokedKey"}
    assert listed["properties"]["more_revoked"]["type"] == "boolean"
    for member in ("revoked", "more_revoked"):
        assert listed["properties"][member]["description"], member
    assert list(revoked["properties"]) == [*schemas["KeyOut"]["properties"], "revoked_at"]
    assert revoked["required"] == [*schemas["KeyOut"]["required"], "revoked_at"]
    assert revoked["properties"]["revoked_at"] == {
        "type": "string",
        "format": "date-time",
        "title": "Revoked At",
        "description": "When it was revoked.",
    }
    assert revoked["properties"]["spent"]["$ref"] == "#/components/schemas/KeySpent"
    assert revoked["description"]
    for member, about in revoked["properties"].items():
        if member != "created_at":
            assert about.get("description"), member


async def test_no_operation_of_the_gateway_claims_a_422(description: dict[str, Any]) -> None:
    """The framework describes one for a route with a path parameter, or a body. No
    route under `/v1/` answers one: a body that isn't of the expected form is a 400
    there, which the route that takes one lists itself, and a path's text is never
    refused."""
    on_the_gateway = {
        name: operation
        for name, operation in operations(description).items()
        if name.split(" ")[1].startswith("/v1/")
    }

    assert set(on_the_gateway) == {
        "GET /v1/models",
        "GET /v1/models/{model}",
        "POST /v1/chat/completions",
        "POST /v1/messages",
        "POST /v1/messages/count_tokens",
        "POST /v1/responses",
    }
    assert on_the_gateway["GET /v1/models/{model}"]["parameters"][0]["in"] == "path"
    assert "requestBody" in on_the_gateway["POST /v1/chat/completions"]
    assert "requestBody" in on_the_gateway["POST /v1/responses"]
    assert "requestBody" in on_the_gateway["POST /v1/messages"]
    assert "requestBody" in on_the_gateway["POST /v1/messages/count_tokens"]
    for name, operation in on_the_gateway.items():
        assert "422" not in operation["responses"], name


async def test_an_invalid_request_is_described_as_the_problem_it_gets(
    description: dict[str, Any],
) -> None:
    turn = operations(description)["POST /api/conversations/{conversation_id}/turns"]

    assert turn["responses"]["422"]["content"]["application/problem+json"]["schema"] == PROBLEM
    # The framework's own description of a 422, which this API never sends.
    assert "HTTPValidationError" not in description["components"]["schemas"]
    assert "ValidationError" not in description["components"]["schemas"]


async def test_a_route_that_needs_a_session_says_it_answers_401_without_one(
    description: dict[str, Any], client: httpx.AsyncClient
) -> None:
    # Asked without a session cookie, a route that needs one answers 401 before it
    # looks at anything else.
    guarded = []
    for name, operation in operations(description).items():
        method, path = name.split(" ")
        response = await client.request(
            method, path.replace("{conversation_id}", str(uuid.uuid4())), json={}
        )
        if response.status_code == 401:
            guarded.append((name, operation))

    assert len(guarded) > 8
    silent = [name for name, operation in guarded if "401" not in operation["responses"]]
    assert silent == [], "Give these routes `responses=NO_SESSION` (actio.api.dependencies)."


async def test_a_real_error_has_what_the_description_promises(
    description: dict[str, Any], client: httpx.AsyncClient
) -> None:
    problem = description["components"]["schemas"]["Problem"]

    no_session = (await client.get("/api/me")).json()
    malformed = (await client.post("/api/session", json={"email": 7})).json()

    assert set(problem["required"]) == {"type", "title", "status", "detail"}
    assert problem["additionalProperties"] is True  # routes add members of their own
    for body in (no_session, malformed):
        assert set(problem["required"]) <= set(body)
    assert "errors" in malformed
