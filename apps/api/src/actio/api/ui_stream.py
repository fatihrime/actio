"""The format a browser's chat library reads: the AI SDK's "UI message stream", version 1.

It is a stream of server-sent events. Each event is one JSON object, a "chunk", on a
`data:` line, and the stream ends with `data: [DONE]`. For an answer that waited its
turn at its model's gate, and reasons first:

    data: {"type":"start","messageId":"…","messageMetadata":{…}}
    data: {"type":"start-step"}
    data: {"type":"data-waits","id":"waits","data":{"behind":2}}
    data: {"type":"data-waits","id":"waits","data":{"behind":1}}
    data: {"type":"data-waits","id":"waits","data":{"behind":0}}
    data: {"type":"reasoning-start","id":"reasoning-0"}
    data: {"type":"reasoning-delta","id":"reasoning-0","delta":"…"}
    data: {"type":"reasoning-end","id":"reasoning-0"}
    data: {"type":"text-start","id":"text-1"}
    data: {"type":"text-delta","id":"text-1","delta":"…"}
    data: {"type":"text-end","id":"text-1"}
    data: {"type":"data-usage-warning","data":{"window":"session","percent":75},"transient":true}
    data: {"type":"finish-step"}
    data: {"type":"finish","finishReason":"stop","messageMetadata":{…}}
    data: [DONE]

For an answer that another model than the one asked writes, in its place, one line more
stands right before the answer's first, after `start-step` and any `data-waits`:

    data: {"type":"message-metadata","messageMetadata":{…}}

It is the metadata `start` said, its turn still `running`, with who answers and why the
model asked doesn't (`answered_by`, `passed_over`), which nobody knew at `start`: the
library merges it into the message's. A turn its own model answers has none there. The
same kind of line says a failed turn's outcome, before its `error`.

The `data-waits` lines are there only for a turn that waited at a model's gate: how many
answers have to end before it starts, each time that changed, and 0 once its turn has
come. Each has the same `id`, so the library keeps one part of the message for them,
whose `data` the next one replaces. The `data-usage-warning` line is there only when the
answer took its account past a share of a usage limit. The names and fields were read
from version 7.0.166 of the `ai` package. A test in
`apps/web` parses recorded streams with that package itself, so a chunk it wouldn't
accept fails there.

A turn whose model calls the chat's tools (ADR 0068) says each call when it comes, as a
tool the library wasn't told of beforehand (`dynamic`), and its end once its tool has
run, or was not; then, before the model is asked again, the step's end and the next's
start. Its parts' numbers go on counting across its requests:

    data: {"type":"reasoning-start","id":"reasoning-0"}
    …
    data: {"type":"tool-input-available","toolCallId":"call-1","toolName":"current_time","input":{"timezone":"Asia/Tokyo"},"dynamic":true}
    data: {"type":"tool-output-available","toolCallId":"call-1","output":{…},"dynamic":true}
    data: {"type":"finish-step"}
    data: {"type":"start-step"}
    data: {"type":"text-start","id":"text-2"}
    …

A call that wasn't run, or whose tool couldn't do what was asked, ends with
`{"type":"tool-output-error","toolCallId":…,"errorText":"…","dynamic":true}`.

Between two events there can be a line that is no event, `: keep-alive`. A reader gets
one whenever the turn has had nothing to say for a while, which keeps a proxy from
closing a connection it takes for dead. The format calls it a comment, and whoever
reads the stream skips it.
"""

import json
from collections.abc import Mapping
from typing import Any, assert_never

from actio.api.no_store import NO_STORE
from actio.chat.answering import (
    AskedAgain,
    CallAnswered,
    CallAsked,
    Called,
    CallFailed,
    Closed,
    Opened,
    Waits,
    Written,
    Wrote,
)

MEDIA_TYPE = "text/event-stream"

HEADERS = {
    "Cache-Control": NO_STORE,  # nothing may keep it, whoever sends it (`actio.api.no_store`)
    "X-Accel-Buffering": "no",  # asks a proxy in between to pass each event on at once
    "x-vercel-ai-ui-message-stream": "v1",
}

DONE = b"data: [DONE]\n\n"

KEEP_ALIVE = b": keep-alive\n\n"
"""Sent to a reader while there is nothing to send: a comment, in the words of
server-sent events. Readers skip it."""

LOST = "The connection to this answer was lost. It may still be being written."
"""What a reader is told when what the turn streams can no longer be read, while the
turn itself may be running on. Whoever shows the conversation should read it again."""

GIVEN_UP = (
    "This answer was given up on before it ended. The conversation shows what was kept of it."
)
"""What a reader is told when a turn ended after it had been given up on: its record is
what giving up wrote, not the ending its reader saw arrive. Whoever shows the
conversation should read it again."""

GONE = "This conversation was deleted while its answer was being written."
"""What a reader is told when a turn ended after its conversation was deleted: nothing
of it was left to record its outcome in."""

FINISH_REASONS = {
    "stop": "stop",
    "length": "length",
    # The library has no finer word: the turn's record in the metadata says which limit.
    "context_window": "length",
    # The library's `length` is a limit on tokens, and this one is on time: the turn's
    # record in the metadata says which.
    "time_limit": "other",
    "tool_calls": "tool-calls",
    "content_filter": "content-filter",
}
"""Why a model stopped, in the words a turn is recorded with and in the stream's."""


def event(chunk: Mapping[str, Any]) -> bytes:
    """One chunk as a server-sent event. A line break inside a text is escaped by JSON,
    so a chunk is always one line."""
    return (
        b"data: " + json.dumps(chunk, separators=(",", ":"), ensure_ascii=False).encode() + b"\n\n"
    )


def usage_warning(window: str, percent: int) -> dict[str, Any]:
    """The chunk that says a usage window has just passed `percent` of its limit.

    A data part of Actio's own: the library hands it to the page as it arrives. It is
    `transient`, so it doesn't become part of the message. It is sent once per window
    and share, just before the turn's outcome: its `finish`, or the metadata and the
    error of a failed turn that was counted all the same.
    """
    return {
        "type": "data-usage-warning",
        "data": {"window": window, "percent": percent},
        "transient": True,
    }


def metadata(about: Mapping[str, Any]) -> dict[str, Any]:
    """The chunk that says an answer's metadata again between `start` and the stream's
    end, `about` whole, its turn's record as it is by then: who answers, and why, once a
    model asked in another's place begins to (`actio.chat.answering.StandsIn`); and the
    outcome of a failed turn, before its `error`, at which the library stops reading.

    Of a kind the library has: it merges the object into the message's metadata, wherever
    in the stream it comes, and hands the message on."""
    return {"type": "message-metadata", "messageMetadata": about}


WAITS_ID = "waits"
"""The `id` of every `data-waits` chunk of a turn: one part of the message holds them."""


def waits(behind: int) -> dict[str, Any]:
    """The chunk that says how many answers have to end before the turn's answer starts:
    `behind`, 1 or more while it waits at its model's gate, and 0 once its turn has come.

    A data part of Actio's own, and not `transient`: the library keeps it in the message,
    and with the same `id` each time it replaces the one part's `data`. So whoever reads
    the stream, from its start whenever they began, ends with the newest.
    """
    return {"type": "data-waits", "id": WAITS_ID, "data": {"behind": behind}}


def for_step(step: Written | Waits | Called | AskedAgain) -> list[dict[str, Any]]:
    """The chunks for one step of an answer: the turn waits at a gate; a part opens,
    grows, or closes; a call of a tool is asked for, and ends; or the model is asked
    again, which ends one step of the library's and starts the next.

    Every step but `StandsIn`, whose chunk is the answer's metadata, which the route has
    (`metadata`). A step it doesn't know is refused, never written as a piece of text."""
    match step:
        case Waits(behind=behind):
            return [waits(behind)]
        case CallAsked(id=call_id, name=name, input=given):
            return [
                {
                    "type": "tool-input-available",
                    "toolCallId": call_id,
                    "toolName": name,
                    "input": given,
                    "dynamic": True,
                }
            ]
        case CallAnswered(id=call_id, output=output):
            return [
                {
                    "type": "tool-output-available",
                    "toolCallId": call_id,
                    "output": output,
                    "dynamic": True,
                }
            ]
        case CallFailed(id=call_id, said=said):
            return [
                {
                    "type": "tool-output-error",
                    "toolCallId": call_id,
                    "errorText": said,
                    "dynamic": True,
                }
            ]
        case AskedAgain():
            return [{"type": "finish-step"}, {"type": "start-step"}]
        case Opened(kind=kind, number=number):
            return [{"type": f"{kind}-start", "id": f"{kind}-{number}"}]
        case Closed(kind=kind, number=number):
            return [{"type": f"{kind}-end", "id": f"{kind}-{number}"}]
        case Wrote(kind=kind, number=number, text=text):
            return [{"type": f"{kind}-delta", "id": f"{kind}-{number}", "delta": text}]
        case _:
            assert_never(step)
