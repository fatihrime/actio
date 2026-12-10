"""The fakellm app: OpenAI's Chat Completions API with predictable answers, and its
Embeddings API with predictable vectors.

Every reply of `fake-chat` echoes the last user message as "Echo: <text>". Each word,
with the whitespace after it, counts as one token. A test can therefore predict every
byte of a response, streamed or not, and the usage numbers that come with it.

`fake-quiet`, the second model served by default (`QUIET`), says nothing by itself: its
reply has no text, and ends as a finished reply does. It says only what `[[say: ...]]`
tells it to, as a model asked for a conversation's title would: an echo would be the
same words for every conversation.

A test can also script the reply, with directives in the last user message:

    [[think: some text]]      reason first: the text streams as reasoning, before the answer
    [[call: name {"a": 1}]]   call a tool instead of answering; repeat for several calls
    [[signature: c2ln]]       give the call scripted before it this thought's signature,
                              as the Gemini API gives one: once a call, any text
    [[fail: 503]]             answer with this HTTP status (a 429 adds `Retry-After: 1`)
    [[fail: 400 some_code]]   the same, with this error code in the body
    [[error: some_code]]      streamed, end the reply with an error event of this code in
                              the place of its finish, as Groq refuses an answer it has
                              streamed; not streamed, a 400 with this code
    [[retry-after: 30]]       the seconds a scripted 429's `Retry-After` says, a whole
                              number, 0 or more; with any other status, or without
                              `[[fail: ...]]`, it changes nothing
    [[drop: 2]]               stream 2 tokens, then end the stream without finishing it
    [[delay: 0.5]]            wait this many seconds before answering
    [[pace: 0.05]]            wait this many seconds between the pieces of a streamed reply
    [[say: Flat tyres]]       for `fake-quiet`, the reply's text; several are joined by a
                              space, in order. `fake-chat` echoes as ever
    [[only: fake-frail]]      keep the message's other directives, before it and after
                              it, to this name, one the fake serves: asked under any
                              other, the reply is as if the message had none

Directives are left out of the echoed text, and work alike under every name the fake
serves, but where `[[only: ...]]` keeps them to one. They live in the message, not in a
control API, so the fake keeps no state between requests, and a test that drives the
whole stack can script it by typing into a chat box.

`[[only: ...]]` is for a model that fails where the one that stands in for it, asked the
same question under another name, answers. Every directive is read under every name all
the same: one that can't be read is the 400 whoever is asked.

After a tool's result (a last message with the role `tool`), `fake-chat` echoes that
result, `fake-quiet` says nothing, and no directive applies. An agent loop scripted to
call a tool therefore gets a plain answer on its next step, instead of the same tool
call again. When the request's earlier answers send calls back with their thoughts'
signatures, the echo names them after the result, in order: "Echo: 18 degrees Signed:
c2ln". So a test sees what a client sent back, from the reply alone.

`POST /v1/embeddings` gives each text a vector made of its words alone (`vector_of`), the
same in every process and on every machine: the words are the text's runs of word
characters, Unicode's, so that Turkish words count, each lower-cased, with Turkish's
dotted and dotless i as one letter and a letter and its accent as one character,
however they were typed (`words_of`); each word adds 1 or -1 at eight places of the
vector, places and signs taken from the SHA-256 digest of the word, never from Python's
`hash`, which differs from process to process; and the sum is scaled to length 1. A text
without a word, or whose words cancel out, gets one fixed vector of length 1. So the same
text always gives the same vector, the order of its words and their case change nothing,
"İZMİR" and "izmir" included, and two texts that share words are nearer by cosine
than two that share none, but where the places of two words meet, which at 1,024 numbers
is rare: a test of a search can say beforehand which text is nearest. Every name the
fake serves embeds; no directive applies to a text, which is only words. A text's tokens
are counted as a message's are.
"""

import asyncio
import base64
import hashlib
import itertools
import json
import math
import re
import struct
import time
import unicodedata
from collections.abc import AsyncIterator, Callable, Collection, Iterable
from dataclasses import dataclass, field

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.sse import EventSourceResponse

from actio_fakellm import __version__
from actio_fakellm.schemas import (
    AssistantMessage,
    ChatCompletion,
    ChatCompletionChunk,
    ChatCompletionRequest,
    Choice,
    ChunkChoice,
    Delta,
    Embedding,
    EmbeddingList,
    EmbeddingRequest,
    EmbeddingUsage,
    ErrorDetail,
    ErrorResponse,
    ExtraContent,
    FinishReason,
    FunctionCall,
    FunctionCallDelta,
    GoogleExtra,
    Message,
    Model,
    ModelList,
    StreamedError,
    StreamedErrorEvent,
    ToolCall,
    ToolCallDelta,
    Usage,
)

QUIET = "fake-quiet"
"""The model that says nothing by itself, and only what `[[say: ...]]` tells it to.
Served under any other name, the fake echoes."""
DEFAULT_MODELS = ("fake-chat", QUIET)
MAX_DELAY_S = 30.0
MAX_PACE_S = 5.0

# One token: a word plus the whitespace after it. Joining the tokens restores the text.
_TOKEN = re.compile(r"\S+\s*")
_DIRECTIVE = re.compile(r"\[\[([\w-]+):\s*(.*?)\]\]", re.DOTALL)
_WHOLE = re.compile(r"[0-9]+")
"""A whole number of 0 or more, in digits alone."""
_CODE = re.compile(r"[\w-]+")
"""An error's code: one word."""
_FRAGMENT = 12
"""How many characters of a tool call's arguments each stream chunk carries."""
_WORD = re.compile(r"\w+")
"""A word of a text to embed: a run of word characters, Unicode's."""
_PLACES = 8
"""How many places of a vector each word adds to: the digest's 32 bytes, 4 a place."""
_DOT_ABOVE = "̇"
"""The dot Python's `lower` writes after the "i" it makes of Turkish's dotted capital
"İ": taken out, so that the word is the one typed in small letters (`words_of`)."""


class ScriptError(ValueError):
    """A directive that fakellm can't read. Reported as a 400, so a test fails loudly."""


@dataclass
class Script:
    """What one reply will do, read from the request."""

    reasoning: list[str] = field(default_factory=list)
    answer: list[str] = field(default_factory=list)
    said: list[str] = field(default_factory=list)
    """What `[[say: ...]]` told the quiet model to say, in order."""
    calls: list[tuple[str, str]] = field(default_factory=list)
    """Tool calls, each a name and its arguments as JSON text."""
    signatures: dict[int, str] = field(default_factory=dict)
    """The thought's signature of each call that has one, by the call's place in
    `calls`."""
    fail: tuple[int, str | None] | None = None
    error: str | None = None
    """The code of the error a streamed reply ends with in the place of its finish, and
    a reply that isn't streamed is refused with."""
    retry_after_s: int = 1
    """What a scripted 429's `Retry-After` says. Nothing else reads it."""
    drop_after: int | None = None
    delay_s: float = 0.0
    pace_s: float = 0.0
    """The wait between two pieces of a streamed reply. A reply that isn't streamed has
    no pieces, and comes at once."""
    only: str | None = None
    """The one name the message's directives are kept to, `[[only: ...]]`: asked under
    any other, the reply is as if the message had none."""


def create_app(
    models: Iterable[str] = DEFAULT_MODELS, clock: Callable[[], float] = time.time
) -> FastAPI:
    """Build a fake that serves `models`. Inject `clock` to fix the `created` timestamps."""
    served = tuple(models)
    ids = itertools.count(1)
    app = FastAPI(title="fakellm", version=__version__)

    @app.exception_handler(RequestValidationError)
    async def invalid_request(_request: Request, exc: RequestValidationError) -> JSONResponse:
        error = exc.errors()[0]
        param = ".".join(str(part) for part in error["loc"][1:])  # drop the leading "body"
        return _error(400, f"{param or 'body'}: {error['msg']}", param=param or None)

    @app.get("/healthz")
    async def healthz() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/v1/models")
    async def list_models() -> ModelList:
        return ModelList(data=[Model(id=name) for name in served])

    @app.post("/v1/chat/completions", response_model=None)
    async def chat_completions(
        request: ChatCompletionRequest,
    ) -> ChatCompletion | EventSourceResponse | JSONResponse:
        if request.model not in served:
            message = f"The model `{request.model}` does not exist."
            return _error(404, message, param="model", code="model_not_found")
        try:
            script = read_script(request, served=served)
        except ScriptError as error:
            return _error(400, f"fakellm: {error}", param="messages")
        if script.fail is not None:
            await asyncio.sleep(script.delay_s)
            return _scripted_failure(*script.fail, retry_after_s=script.retry_after_s)

        completion_id = f"chatcmpl-fake-{next(ids):06d}"
        created = int(clock())
        finish_reason = _apply_limit(script, request.max_completion_tokens or request.max_tokens)
        calls = [
            ToolCall(
                id=f"call_fake_{place + 1:06d}",
                function=FunctionCall(name=name, arguments=arguments),
                extra_content=_signed(script.signatures.get(place)),
            )
            for place, (name, arguments) in enumerate(script.calls)
        ]
        prompt_tokens = sum(_count_tokens(message.text()) for message in request.messages)
        completion_tokens = (
            len(script.reasoning)
            + len(script.answer)
            + sum(_count_tokens(f"{name} {arguments}") for name, arguments in script.calls)
        )
        usage = Usage(
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            total_tokens=prompt_tokens + completion_tokens,
        )

        if not request.stream:
            await asyncio.sleep(script.delay_s)
            if script.error is not None:  # as Groq refuses a whole answer
                message = f"fakellm: scripted error ({script.error})"
                return _error(400, message, code=script.error)
            reply = AssistantMessage(
                content=None if calls else "".join(script.answer),
                reasoning="".join(script.reasoning) or None,
                tool_calls=calls or None,
            )
            return ChatCompletion(
                id=completion_id,
                created=created,
                model=request.model,
                choices=[Choice(message=reply, finish_reason=finish_reason)],
                usage=usage,
            )

        def chunk(delta: Delta | None = None, *, last: bool = False) -> ChatCompletionChunk:
            if delta is None:  # OpenAI's extra, final chunk: usage and no choices
                choices = []
            else:
                reason = finish_reason if last else None
                choices = [ChunkChoice(delta=delta, finish_reason=reason)]
            return ChatCompletionChunk(
                id=completion_id,
                created=created,
                model=request.model,
                choices=choices,
                usage=usage if delta is None else None,
            )

        tokens = [
            *(chunk(Delta(reasoning=token)) for token in script.reasoning),
            *(chunk(Delta(content=token)) for token in script.answer),
        ]
        chunks = [chunk(Delta(role="assistant", content="")), *tokens]
        if script.drop_after is not None:
            # The connection "drops": no finish reason, no usage, no [DONE]. A scripted
            # error still comes, after the tokens that came.
            chunks = chunks[: 1 + script.drop_after]
            return _stream(chunks, script, finished=False)
        for index, call in enumerate(calls):
            chunks += [chunk(delta) for delta in _tool_call_deltas(index, call)]
        if script.error is not None:
            # In the place of the finish: no finish reason, no usage, no [DONE].
            return _stream(chunks, script, finished=False)
        chunks.append(chunk(Delta(), last=True))
        if request.stream_options is not None and request.stream_options.include_usage:
            chunks.append(chunk())
        return _stream(chunks, script, finished=True)

    @app.post("/v1/embeddings", response_model=None)
    async def embeddings(request: EmbeddingRequest) -> EmbeddingList | JSONResponse:
        if request.model not in served:
            message = f"The model `{request.model}` does not exist."
            return _error(404, message, param="model", code="model_not_found")
        texts = [request.input] if isinstance(request.input, str) else request.input
        vectors = [vector_of(text, request.dimensions) for text in texts]
        tokens = sum(_count_tokens(text) for text in texts)
        return EmbeddingList(
            data=[
                Embedding(index=index, embedding=_encoded(vector, request.encoding_format))
                for index, vector in enumerate(vectors)
            ],
            model=request.model,
            usage=EmbeddingUsage(prompt_tokens=tokens, total_tokens=tokens),
        )

    return app


def words_of(text: str) -> list[str]:
    """The words of a text to embed, each as it counts: the runs of word characters of
    the text with each letter and its accent as one character (Unicode's form NFC, so
    that "café" is one word however it was typed), lower-cased, and with Turkish's two
    letters i folded into one. Python's `lower` knows no language: it leaves the dotless
    "ı" as it is, and makes of the dotted capital "İ" an "i" and a dot above of its own.
    Without the folding, "İZMİR", "İzmir", "izmir" and "IZMIR" would be four words."""
    composed = unicodedata.normalize("NFC", text)
    return [
        word.lower().replace(_DOT_ABOVE, "").replace("ı", "i") for word in _WORD.findall(composed)
    ]


def vector_of(text: str, dimensions: int = 1024) -> list[float]:
    """The vector of `text`, of `dimensions` numbers, from its words alone (`words_of`):
    each word adds 1 or -1 at `_PLACES` places, each place and sign from 4 bytes of the
    word's SHA-256 digest, and the sum is scaled to length 1. A text without a word, or
    whose words cancel out, is the first place alone."""
    sums = [0] * dimensions
    for word in words_of(text):
        digest = hashlib.sha256(word.encode()).digest()
        for start in range(0, 4 * _PLACES, 4):
            drawn = int.from_bytes(digest[start : start + 4], "little")
            sums[(drawn >> 1) % dimensions] += 1 if drawn & 1 else -1
    length = math.sqrt(sum(value * value for value in sums))
    if length == 0:
        return [1.0] + [0.0] * (dimensions - 1)
    return [value / length for value in sums]


def _encoded(vector: list[float], encoding: str) -> list[float] | str:
    """A vector as an answer writes it: its numbers, or with `base64`, the base64 of its
    numbers as little-endian 32-bit floats, as OpenAI's API writes them."""
    if encoding == "float":
        return vector
    return base64.b64encode(struct.pack(f"<{len(vector)}f", *vector)).decode("ascii")


def read_script(request: ChatCompletionRequest, *, served: Collection[str]) -> Script:
    """The reply's script: an echo, or for the quiet model what it was told to say,
    changed by the directives in the last user message. Those are read whatever the
    name asked, and kept to the one of `served` that `[[only: ...]]` names, if any."""
    quiet = request.model == QUIET
    last = request.messages[-1]
    if last.role == "tool":
        if quiet:
            return Script()
        reply = f"Echo: {last.text()}"
        if signed := _signatures_sent_back(request.messages):
            reply += " Signed: " + " ".join(signed)
        return Script(answer=_TOKEN.findall(reply))

    text = next((m.text() for m in reversed(request.messages) if m.role == "user"), "")
    directives = _DIRECTIVE.findall(text)
    script = Script()
    for name, raw in directives:
        value = raw.strip()
        try:
            _apply(script, name, value)
        except ScriptError:
            raise
        except ValueError as error:
            raise ScriptError(f"can't read the directive [[{name}: {value}]]") from error
    if script.only is not None and script.only not in served:
        raise ScriptError(f"[[only: {script.only}]] names a model this fake doesn't serve")
    if script.only is not None and script.only != request.model:
        # Asked under another name than the one named: as if the message had none.
        script = Script()
    if directives:  # leave them out of the echo, and tidy the spaces they leave behind
        text = " ".join(_DIRECTIVE.sub(" ", text).split())
    if not script.calls:
        reply = " ".join(script.said) if quiet else f"Echo: {text}"
        script.answer = _TOKEN.findall(reply)
    return script


def _apply(script: Script, name: str, value: str) -> None:
    match name:
        case "think":
            script.reasoning += _TOKEN.findall(value)
        case "call":
            tool, _, arguments = value.partition(" ")
            arguments = arguments.strip() or "{}"
            if not tool or not isinstance(json.loads(arguments), dict):
                raise ValueError(value)
            script.calls.append((tool, arguments))
        case "signature":
            # The call scripted before it, and once: a call after it has none of its own.
            place = len(script.calls) - 1
            if not value or place < 0 or place in script.signatures:
                raise ValueError(value)
            script.signatures[place] = value
        case "error":
            if _CODE.fullmatch(value) is None:
                raise ValueError(value)
            script.error = value
        case "fail":
            status, _, code = value.partition(" ")
            if not 400 <= int(status) <= 599:
                raise ValueError(value)
            script.fail = (int(status), code.strip() or None)
        case "retry-after":
            if _WHOLE.fullmatch(value) is None:
                raise ValueError(value)
            script.retry_after_s = int(value)
        case "drop":
            script.drop_after = int(value)
            if script.drop_after < 0:
                raise ValueError(value)
        case "delay":
            script.delay_s = float(value)
            if not 0 <= script.delay_s <= MAX_DELAY_S:
                raise ValueError(value)
        case "pace":
            script.pace_s = float(value)
            if not 0 <= script.pace_s <= MAX_PACE_S:
                raise ValueError(value)
        case "say":
            if not value:
                raise ValueError(value)
            script.said.append(value)
        case "only":
            # A name, and once: a second is a mistake, whichever name it gives. Which
            # names are served, `read_script` knows.
            if not value or script.only is not None:
                raise ValueError(value)
            script.only = value
        case _:
            raise ScriptError(f"unknown directive [[{name}: ...]]")


def _apply_limit(script: Script, limit: int | None) -> FinishReason:
    """Cut the reasoning, then the answer, to the request's output limit.

    Tool calls are never cut: half a JSON object is of no use to a test.
    """
    cut = limit is not None and len(script.reasoning) + len(script.answer) > limit
    if limit is not None:
        script.reasoning = script.reasoning[:limit]
        script.answer = script.answer[: limit - len(script.reasoning)]
    if script.calls:
        return "tool_calls"
    return "length" if cut else "stop"


def _signed(signature: str | None) -> ExtraContent | None:
    """A call's member that carries its thought's signature, as the Gemini API writes it:
    `extra_content.google.thought_signature`. None for a call that has none."""
    if signature is None:
        return None
    return ExtraContent(google=GoogleExtra(thought_signature=signature))


def _signatures_sent_back(messages: list[Message]) -> list[str]:
    """The thoughts' signatures of the calls the request's earlier answers send back, in
    order: `extra_content.google.thought_signature`, a string that isn't empty, as the
    Gemini API reads one. The calls are a message's extra members, as they came: anything
    else in that place is no signature."""
    found: list[str] = []
    for message in messages:
        calls = (message.model_extra or {}).get("tool_calls")
        if message.role != "assistant" or not isinstance(calls, list):
            continue
        for call in calls:
            extra = call.get("extra_content") if isinstance(call, dict) else None
            google = extra.get("google") if isinstance(extra, dict) else None
            signature = google.get("thought_signature") if isinstance(google, dict) else None
            if isinstance(signature, str) and signature:
                found.append(signature)
    return found


def _tool_call_deltas(index: int, call: ToolCall) -> list[Delta]:
    """One tool call as OpenAI streams it: its id and name first, then its arguments'
    JSON text in fragments, which the client has to join. Its thought's signature, if
    it has one, comes on the opening fragment, as the Gemini API sends it."""
    arguments = call.function.arguments
    opening = ToolCallDelta(
        index=index,
        id=call.id,
        type="function",
        function=FunctionCallDelta(name=call.function.name, arguments=""),
        extra_content=call.extra_content,
    )
    fragments = [
        ToolCallDelta(
            index=index, function=FunctionCallDelta(arguments=arguments[i : i + _FRAGMENT])
        )
        for i in range(0, len(arguments), _FRAGMENT)
    ]
    return [Delta(tool_calls=[part]) for part in (opening, *fragments)]


def _count_tokens(text: str) -> int:
    return len(_TOKEN.findall(text))


def _stream(
    chunks: list[ChatCompletionChunk], script: Script, *, finished: bool
) -> EventSourceResponse:
    return EventSourceResponse(
        _sse(chunks, script, finished=finished), headers={"Cache-Control": "no-cache"}
    )


async def _sse(
    chunks: list[ChatCompletionChunk], script: Script, *, finished: bool
) -> AsyncIterator[str]:
    """OpenAI's stream format: one `data:` event per chunk, then `data: [DONE]`. A
    scripted error is one more piece after the chunks, as Groq's layer sends one."""
    events = [f"data: {chunk.model_dump_json()}\n\n" for chunk in chunks]
    if script.error is not None:
        events.append(_error_event(script.error, chunks))
    await asyncio.sleep(script.delay_s)
    for position, event in enumerate(events):
        if position > 0:
            await asyncio.sleep(script.pace_s)
        yield event
    if finished:
        yield "data: [DONE]\n\n"


def _error_event(code: str, chunks: list[ChatCompletionChunk]) -> str:
    """The error a stream ends with, as Groq's layer writes one: a line `event: error`,
    then the error, which quotes what the model wrote in the chunks that came."""
    written = "".join(chunk.choices[0].delta.content or "" for chunk in chunks if chunk.choices)
    error = StreamedError(
        message=f"fakellm: scripted error ({code})", code=code, failed_generation=written
    )
    return f"event: error\ndata: {StreamedErrorEvent(error=error).model_dump_json()}\n\n"


def _scripted_failure(status: int, code: str | None, *, retry_after_s: int) -> JSONResponse:
    kind = "invalid_request_error" if status < 500 else "server_error"
    response = _error(status, f"fakellm: scripted failure ({status})", code=code, kind=kind)
    if status == 429:
        response.headers["Retry-After"] = str(retry_after_s)
    return response


def _error(
    status: int,
    message: str,
    *,
    param: str | None = None,
    code: str | None = None,
    kind: str = "invalid_request_error",
) -> JSONResponse:
    """An error in OpenAI's format, which SDKs turn into typed exceptions."""
    body = ErrorResponse(error=ErrorDetail(message=message, type=kind, param=param, code=code))
    return JSONResponse(body.model_dump(), status_code=status)
