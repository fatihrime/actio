"""Ollama, through its native API, so that a model never answers from a shortened prompt.

Ollama runs models on two engines, and they treat the context window differently
(measured against Ollama 0.40.16; see ADR 0007):

- **The default engine** (models in the GGUF format) enforces the window, and by default
  it does so quietly: a prompt that doesn't fit loses its start, system prompt included,
  and the answer still arrives with status 200. Two flags on every request turn that off:
  - `"truncate": false`: such a prompt is refused with HTTP 400, which becomes
    `ContextOverflowError`;
  - `"shift": false`: an answer that fills the window stops there
    (`FinishReason.LENGTH`) instead of pushing the oldest tokens out to keep writing.
- **The MLX engine** (the usual build on Apple Silicon) ignores the window, and the two
  flags with it. It reads every prompt in full, so nothing is cut there either, but
  nothing stops an answer except its token limit, and memory grows with the conversation.

So every request also carries a token limit for the answer (`num_predict`): on the MLX
engine it is the only bound there is. `ModelInfo.enforces_window` says which engine a
model runs on.

Only `/api/chat` can do this: Ollama's OpenAI-compatible endpoint can't set the window.
Older servers may ignore the flags, which would bring the quiet cut back, so the adapter
refuses servers older than `MIN_VERSION`.

A request's instructions, every `System` wherever it stands, are sent as one message of
the role `system`, first, joined in their order by a blank line (`chat.as_sent`). The
shipped local model, given one instruction before the conversation and one before its
last question, followed both in 11 answers of 11 joined, and in 1 of 11 with each at its
place (ADR 0047).

A call of a tool comes whole, in one line, once the model has written all of it, and
the stream says nothing while the model writes it: after the answer's words, or before
any line at all when the call comes first. Measured on 0.40.16, the shipped local model
was silent for 10 to 26 s before a call after its words, and for 37 to 95 s before a
call with none. So a request that offers tools is given its answer's time alone
(`Timeouts.answer_s`), and neither the first line's time nor the time between two lines
ends it sooner (`_timed_for_whole_calls`, ADR 0028, revision of 2026-12-07). A request
that offers none, and a load ahead, are given all three.

Texts are embedded through `/api/embed`, which can be told not to cut a text that is too
long for the model: `"truncate": false`, and the server refuses the text instead. Its
default cuts the text without a word, as the chat's does a prompt; its OpenAI-compatible
route cut one all the same when told not to (ADR 0054). A model is asked what it can do
before it is first sent texts: one that can't embed is never sent any, since Ollama
0.40.16 answered a chat model's name there with an error, and had the model loaded with
a window of 4,096 afterwards in the place of the 8,192 it was loaded with: the next
question's load took 1.37 s, where the one before it took 4 ms.
"""

import json
import re
from collections.abc import AsyncGenerator, Sequence
from contextlib import aclosing
from dataclasses import dataclass, replace
from typing import Any

import httpx2

from actio_llm.chat import (
    Assistant,
    ChatRequest,
    Finish,
    FinishReason,
    Message,
    ReasoningDelta,
    StreamEvent,
    System,
    TextDelta,
    Timings,
    ToolCall,
    ToolResult,
    Usage,
    User,
    as_sent,
)
from actio_llm.embedding import Embedded, counted, embedding_time, to_embed, vectors_of
from actio_llm.errors import (
    ContextOverflowError,
    LLMError,
    ModelNotFoundError,
    ProviderError,
    ProviderUnavailableError,
    RequestRejectedError,
    StreamInterruptedError,
    UnsupportedFeatureError,
    UnsupportedServerError,
)
from actio_llm.wire import Timeouts, read_to_end, request_json, stream_lines

MIN_VERSION = (0, 40, 0)
"""The oldest Ollama this adapter accepts: the release line its strict flags were measured on."""

ANSWER_CAP = 4096
"""The most tokens an answer may have when a request names no limit and no window.

An answer is never unbounded. On the MLX engine nothing else would stop it: a small
reasoning model, left to its defaults, was measured thinking for 7,297 tokens (three
minutes) before saying hello."""

_OVERFLOW = re.compile(r"\((\d+) tokens\) exceeds the available context size \((\d+) tokens\)")
_OVERFLOWS = ("exceeds the available context size", "exceeds the context length")
"""What Ollama's refusal of a request too long for its model says: a chat's, and a text's
to embed."""
_VERSION = re.compile(r"\d+(?:\.\d+)*")


@dataclass(frozen=True, slots=True)
class LocalModel:
    """A model on the server's disk, from `GET /api/tags`."""

    name: str
    size_bytes: int
    parameter_size: str | None
    quantization: str | None


@dataclass(frozen=True, slots=True)
class ModelInfo:
    """What a model can do, from `POST /api/show`."""

    name: str
    capabilities: frozenset[str]
    """Such as `completion`, `tools`, `thinking`, `vision`."""
    context_length: int | None
    """The largest context window the model was built for. What it runs with is the
    request's `context_window`."""
    thinking_levels: tuple[str, ...]
    """Named reasoning levels, such as `low`, for models that have them."""
    parameter_size: str | None
    quantization: str | None
    runner: str | None = None
    """The engine Ollama runs the model on, when it names one: `mlx` for Apple Silicon
    builds, `llamacpp` (or nothing, for older model files) for the default engine."""

    def can(self, capability: str) -> bool:
        return capability in self.capabilities

    @property
    def enforces_window(self) -> bool:
        """Whether Ollama holds this model to a request's `context_window`.

        True on the default engine: a prompt that doesn't fit is refused, and an answer
        stops when the window is full. False on the MLX engine, which ignores the window:
        the prompt is read in full whatever its size, and only the answer's token limit
        applies. There the window is the caller's own budget, and `Usage.input_tokens`
        says how large the prompt really was.
        """
        return self.runner != "mlx"


class Ollama:
    """Chat with the models of one Ollama server.

    `client` is an `httpx2.AsyncClient` whose `base_url` is the server, such as
    `http://127.0.0.1:11434`. The caller owns and closes it.
    """

    def __init__(
        self,
        client: httpx2.AsyncClient,
        *,
        keep_alive: str | int = "5m",
        timeouts: Timeouts | None = None,
        check_version: bool = True,
    ) -> None:
        self._client = client
        self._keep_alive = keep_alive
        self._timeouts = timeouts or Timeouts()
        self._version_ok = not check_version
        self._embedders: set[str] = set()
        """The models the server said can embed, each until the server refuses a request
        of its texts, or fails at one (`embed`)."""

    @property
    def timeouts(self) -> Timeouts:
        """How long it waits at each stage of a call, as it was given them; a request
        that offers tools has the answer's time for its first line and between two lines
        too (`stream`)."""
        return self._timeouts

    # --- Chat ------------------------------------------------------------------------

    async def stream(self, request: ChatRequest) -> AsyncGenerator[StreamEvent]:
        """Send `request` and yield the answer as it is written; a `Finish` comes last.

        Closing the generator closes the connection, and Ollama stops generating. After
        the final chunk, the rest of the body is read for a moment at the most, and
        nothing of it handed on, before the `Finish` is handed on, so that the
        connection is kept for the next request (`wire.read_to_end`).

        A request that offers tools is given its answer's time for its first line and
        between two lines too, since a call comes whole (`_timed_for_whole_calls`).
        """
        await self._ensure_supported()
        parser = _Parser()
        lines = stream_lines(
            self._client,
            "/api/chat",
            _body(request, self._keep_alive),
            provider="Ollama",
            timeouts=_timed_for_whole_calls(request, self._timeouts),
            rejection=lambda response, text: _rejection(response.status_code, text, request.model),
        )
        async with aclosing(lines):  # closing this stream must close the connection too
            async for line in lines:
                for event in parser.feed(line):
                    if isinstance(event, Finish):  # in the final chunk, after its other events
                        await read_to_end(lines, timeouts=self._timeouts)
                    yield event
                if parser.finished:
                    return
        raise StreamInterruptedError("Ollama's answer ended without its final chunk")

    async def load(self, model: str, *, context_window: int | None = None) -> None:
        """Have the server load `model` into memory before it is asked anything, and
        return once the server says that it has. A model that is loaded already is
        answered in milliseconds, and kept for `keep_alive` from then.

        The request is the chat request `stream` sends for `model` and `context_window`,
        with no messages: Ollama loads the model and answers one line, with the done
        reason `load`. Everything else in it must be what a chat sends. Measured on
        Ollama 0.40.16 (ADR 0026): after a load without `"shift": false`, the next
        question loaded the model again, for 1.4 to 3.4 s.

        The server's answer is waited for as long as the first line of a chat that offers
        no tools is (`Timeouts.first_event_s`, or `Timeouts.answer_s` when that is
        shorter): a cold load takes seconds. Hanging up before it comes abandons the load
        at the server. Once it came, the rest of the body is read before this returns, as
        after an answer's final chunk, so that the connection is kept for the question
        after.
        """
        await self._ensure_supported()
        # A request needs a message to be made; the load sends none.
        chat = ChatRequest(model=model, messages=[User("")], context_window=context_window)
        lines = stream_lines(
            self._client,
            "/api/chat",
            {**_body(chat, self._keep_alive), "messages": []},
            provider="Ollama",
            timeouts=self._timeouts,
            rejection=lambda response, text: _rejection(response.status_code, text, model),
        )
        parser = _Parser()  # the one line is read as an answer's last one is
        async with aclosing(lines):
            async for line in lines:
                parser.feed(line)
                if parser.finished:
                    await read_to_end(lines, timeouts=self._timeouts)
                    return
        raise StreamInterruptedError("Ollama's answer ended before it said the model was loaded")

    # --- Embedding texts -------------------------------------------------------------

    async def embed(self, model: str, texts: Sequence[str]) -> Embedded:
        """The vectors `model` gives `texts`, one for each, in their order, by the rules
        of `actio_llm.embedding`: no texts send nothing, and one `str`, or a text that
        says nothing, is refused before anything is sent.

        Before `model` is first sent texts, the server is asked what it can do: a model
        without `embedding` among its capabilities is an `UnsupportedFeatureError`, and
        is sent none. Measured on Ollama 0.40.16, a chat model asked to embed answered
        HTTP 501, and was loaded with a window of 4,096 afterwards, in the place of the
        8,192 it had: the next question to it waited 1.37 s for its load. The models
        that can are remembered while the server takes their texts: one whose request
        the server refused or failed is asked about again before its next texts, as one
        that couldn't is. A model the server hasn't got is the `ModelNotFoundError` of
        `describe`.

        The request sends the texts whole: `"truncate": false`, by which a text too long
        for the model is refused, a `ContextOverflowError`, where the server's default
        would cut it without a word. It sends no `options`: a request that named a
        window loaded the model anew with it, and the model so loaded was let go when
        the chat model was next loaded. Nor `dimensions`: the vectors' length is the
        model's own. It is given as long as a load ahead (`embedding_time`)."""
        sending = to_embed(texts)
        if not sending:
            return Embedded([], 0)
        await self._ensure_supported()
        if model not in self._embedders:
            if not (await self.describe(model)).can("embedding"):
                raise UnsupportedFeatureError(
                    f"model {model!r} on Ollama can't embed texts: it has no `embedding`"
                    " among its capabilities"
                )
            self._embedders.add(model)
        try:
            data = await request_json(
                self._client,
                "POST",
                "/api/embed",
                body={
                    "model": model,
                    "input": sending,
                    "truncate": False,
                    "keep_alive": self._keep_alive,
                },
                provider="Ollama",
                timeouts=self._timeouts,
                rejection=lambda response, text: _rejection(response.status_code, text, model),
                within_s=embedding_time(self._timeouts),
            )
        except ContextOverflowError:
            raise  # the text's fault, which says nothing of the model
        except (RequestRejectedError, ProviderError):
            # The server refused the request, or failed at it: the name may be another
            # model's by now, so it is asked about again before it is sent more.
            self._embedders.discard(model)
            raise
        return Embedded(
            vectors_of("Ollama", data.get("embeddings"), len(sending)),
            counted(data.get("prompt_eval_count")),
        )

    # --- The server and its models ---------------------------------------------------

    async def version(self) -> tuple[int, ...]:
        """The server's version, such as `(0, 40, 16)`."""
        data = await self._json("GET", "/api/version")
        match = _VERSION.match(str(data.get("version", "")))
        if match is None:
            raise ProviderError(f"Ollama reported a version that can't be read: {data!r}")
        parts = tuple(int(part) for part in match[0].split("."))
        return parts + (0,) * (3 - len(parts))

    async def models(self) -> list[LocalModel]:
        """The models on the server's disk."""
        data = await self._json("GET", "/api/tags")
        found = []
        for entry in data.get("models") or ():
            details = entry.get("details") or {}
            found.append(
                LocalModel(
                    name=str(entry.get("name", "")),
                    size_bytes=int(entry.get("size", 0)),
                    parameter_size=details.get("parameter_size"),
                    quantization=details.get("quantization_level"),
                )
            )
        return found

    async def describe(self, model: str) -> ModelInfo:
        """What `model` can do. Ask before sending `thinking` or tools to a model."""
        data = await self._json("POST", "/api/show", body={"model": model}, model=model)
        details = data.get("details") or {}
        info = data.get("model_info") or {}
        # The key carries the model's architecture, such as `granite.context_length`.
        context = next(
            (v for k, v in info.items() if k.endswith(".context_length") and isinstance(v, int)),
            None,
        )
        thinking = data.get("thinking") or {}
        levels = tuple(v for v in thinking.get("values") or () if isinstance(v, str))
        return ModelInfo(
            name=model,
            capabilities=frozenset(data.get("capabilities") or ()),
            context_length=context,
            thinking_levels=levels,
            parameter_size=details.get("parameter_size"),
            quantization=details.get("quantization_level"),
            runner=details.get("runner") or None,
        )

    # --- Plumbing --------------------------------------------------------------------

    async def _ensure_supported(self) -> None:
        if self._version_ok:
            return
        version = await self.version()
        if version < MIN_VERSION:
            raise UnsupportedServerError(
                f"Ollama {_dotted(version)} is older than {_dotted(MIN_VERSION)}, the oldest "
                "version tested to refuse a prompt that doesn't fit instead of cutting it. "
                "Upgrade Ollama."
            )
        self._version_ok = True

    async def _json(
        self, method: str, path: str, *, body: dict[str, Any] | None = None, model: str = ""
    ) -> dict[str, Any]:
        return await request_json(
            self._client,
            method,
            path,
            body=body,
            provider="Ollama",
            timeouts=self._timeouts,
            rejection=lambda response, text: _rejection(response.status_code, text, model),
        )


class _Parser:
    """Turns the lines of one `/api/chat` stream into events."""

    def __init__(self) -> None:
        self.finished = False
        self._tool_calls = 0

    def feed(self, line: str) -> list[StreamEvent]:
        try:
            chunk = json.loads(line)
        except (ValueError, RecursionError) as error:
            # Its length alone: its start may hold part of what the model wrote.
            raise ProviderError(
                f"Ollama sent a line that isn't JSON ({len(line)} characters)"
            ) from error
        if not isinstance(chunk, dict):
            # The same: a line that is JSON and no object may be the model's words too.
            raise ProviderError(
                f"Ollama sent a line that isn't a JSON object ({len(line)} characters)"
            )
        if "error" in chunk:
            raise StreamInterruptedError(f"Ollama reported an error mid-answer: {chunk['error']}")

        events: list[StreamEvent] = []
        message = chunk.get("message") or {}
        if thinking := message.get("thinking"):
            events.append(ReasoningDelta(thinking))
        if content := message.get("content"):
            events.append(TextDelta(content))
        # A tool call arrives whole, in one chunk, with its arguments already parsed.
        events.extend(self._tool_call(call) for call in message.get("tool_calls") or ())
        if chunk.get("done"):
            self.finished = True
            events.append(self._finish(chunk))
        return events

    def _tool_call(self, call: Any) -> ToolCall:
        function = call.get("function") if isinstance(call, dict) else None
        name = function.get("name") if isinstance(function, dict) else None
        arguments = function.get("arguments", {}) if isinstance(function, dict) else None
        if not isinstance(name, str) or not name or not isinstance(arguments, dict):
            raise ProviderError(f"Ollama sent a tool call that can't be read: {call!r}")
        self._tool_calls += 1
        return ToolCall(
            id=call.get("id") or f"call_{self._tool_calls}", name=name, arguments=arguments
        )

    def _finish(self, chunk: dict[str, Any]) -> Finish:
        if chunk.get("done_reason") == "length":
            reason = FinishReason.LENGTH
        elif self._tool_calls:
            # Ollama says "stop" here too; the neutral format names it, as OpenAI does.
            reason = FinishReason.TOOL_CALLS
        else:
            reason = FinishReason.STOP
        input_tokens = _count(chunk, "prompt_eval_count")
        usage = Usage(
            input_tokens=input_tokens,
            output_tokens=_count(chunk, "eval_count"),
            cached_input_tokens=min(_count(chunk, "prompt_eval_cached_count"), input_tokens),
        )
        timings = Timings(
            load_ms=_count(chunk, "load_duration") // 1_000_000,
            prompt_ms=_count(chunk, "prompt_eval_duration") // 1_000_000,
            generation_ms=_count(chunk, "eval_duration") // 1_000_000,
            total_ms=_count(chunk, "total_duration") // 1_000_000,
        )
        return Finish(reason, usage, timings)


def _count(chunk: dict[str, Any], key: str) -> int:
    """A counter from the final chunk; 0 when Ollama left it out."""
    value = chunk.get(key, 0)
    return value if isinstance(value, int) and value > 0 else 0


def _timed_for_whole_calls(request: ChatRequest, timeouts: Timeouts) -> Timeouts:
    """The times `request` is given. One that offers tools may be answered with a call,
    which Ollama hands over whole, and says nothing while the model writes it: so it has
    the answer's time alone, for its first line and between two lines too. That time
    still bounds it, as every answer: with no line come when it is over, the server
    didn't start answering in time, and after one, the answer took too long. One that
    offers none is given `timeouts` as they are: then every piece is streamed as it is
    written, a thought's too, and a silence between two lines is a server that stopped."""
    if not request.tools:
        return timeouts
    return replace(timeouts, first_event_s=timeouts.answer_s, idle_s=timeouts.answer_s)


def _body(request: ChatRequest, keep_alive: str | int) -> dict[str, Any]:
    body: dict[str, Any] = {
        "model": request.model,
        "messages": [_message(message) for message in as_sent(request.messages)],
        "stream": True,
        "truncate": False,
        "shift": False,
        "keep_alive": keep_alive,
    }
    # The answer's limit is always sent, and never larger than the window: on the MLX
    # engine it is the only thing that stops an answer.
    named = [n for n in (request.max_output_tokens, request.context_window) if n is not None]
    options: dict[str, Any] = {}
    if request.context_window is not None:
        options["num_ctx"] = request.context_window
    options["num_predict"] = min(named, default=ANSWER_CAP)
    if request.temperature is not None:
        options["temperature"] = request.temperature
    if request.top_p is not None:
        options["top_p"] = request.top_p
    if request.seed is not None:
        options["seed"] = request.seed
    if request.stop:
        options["stop"] = list(request.stop)
    body["options"] = options
    if request.tools:
        body["tools"] = [
            {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description,
                    "parameters": dict(tool.parameters),
                },
            }
            for tool in request.tools
        ]
    # A call required of the model (`request.must_call`) isn't written: this API has no
    # member for it. Measured on Ollama 0.40.16, `tool_choice` isn't read at all, and a
    # model with tools calls one, or answers in words, as it chooses (ADR 0037).
    if request.thinking is not None:
        body["think"] = request.thinking
    return body


def _message(message: Message) -> dict[str, Any]:
    match message:
        case System(content=content):
            return {"role": "system", "content": content}
        case User(content=content):
            return {"role": "user", "content": content}
        case Assistant():
            out: dict[str, Any] = {"role": "assistant", "content": message.content}
            if message.reasoning:
                out["thinking"] = message.reasoning
            if message.tool_calls:
                # A call's signature (`ToolCall.signature`) isn't written: this API has
                # no place for one, and Ollama gives none.
                out["tool_calls"] = [
                    {
                        "type": "function",
                        "function": {
                            "index": index,
                            "name": call.name,
                            "arguments": dict(call.arguments),
                        },
                    }
                    for index, call in enumerate(message.tool_calls)
                ]
            return out
        case ToolResult():
            # Ollama links a result to its call by the tool's name, not by an id.
            return {"role": "tool", "tool_name": message.name, "content": message.content}


def _rejection(status: int, body: str, model: str) -> LLMError:
    """The error for a response that isn't 200. Ollama's errors are `{"error": "..."}`."""
    detail = _error_text(body)
    if status == 404:
        return ModelNotFoundError(model, detail)
    if status in (502, 503, 504):
        return ProviderUnavailableError(
            f"Ollama is overloaded or restarting (HTTP {status}): {detail}"
        )
    if status >= 500:
        return ProviderError(f"Ollama failed (HTTP {status}): {detail}")
    # A chat's prompt that doesn't fit, which names both sizes, and a text to embed too
    # long for its model, which names neither: Ollama 0.40.16 refused that one with 413
    # for some texts, and with 400 for longer ones.
    if any(words in detail for words in _OVERFLOWS):
        sizes = _OVERFLOW.search(detail)
        return ContextOverflowError(
            detail,
            prompt_tokens=int(sizes[1]) if sizes else None,
            context_window=int(sizes[2]) if sizes else None,
        )
    if "does not support" in detail:
        return UnsupportedFeatureError(detail)
    return RequestRejectedError(f"Ollama refused the request (HTTP {status}): {detail}")


def _error_text(body: str) -> str:
    try:
        data = json.loads(body)
    except (ValueError, RecursionError):
        data = None
    if isinstance(data, dict) and isinstance(data.get("error"), str):
        return str(data["error"])
    return body.strip()[:500] or "(empty response)"


def _dotted(version: tuple[int, ...]) -> str:
    return ".".join(map(str, version))
