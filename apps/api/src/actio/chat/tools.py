"""The chat's tools: what a turn's model may call, and Actio runs (ADR 0068).

A tool is a name, a description and a JSON Schema of its arguments, the three a model is
shown of it (`actio_llm.ToolSpec`), and one coroutine that runs it with the arguments a
model gave and the moment it is run at, `now`, never the clock itself. It gives back two
things (`Ran`): what the model is told, as text, and what is shown and kept of it, a
small JSON object: what the page will draw, never the text the model read. A tool that
can't do what was asked raises `ToolError`, which carries the one sentence the model is
told, and the person shown: never what the model wrote.

The tools on offer are a `Toolbox`, by name, built once when the app is made, and handed
to the routes as the catalog is (`actio.api.dependencies.Tools`), so that a test puts
tools of its own in. The shipped one holds `current_time` alone (`shipped`).

How a turn offers them, runs a call, and what it does with what a tool gives or raises,
are `actio.chat.answering`'s: nothing here counts, logs or limits anything. Adding a tool
is one class here, with the three of its `spec` and its `run`, and a place in
`shipped`.
"""

from collections.abc import Iterable, Iterator, Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime, tzinfo
from typing import Any, Protocol
from zoneinfo import ZoneInfo

from actio_llm import ToolSpec


class ToolError(Exception):
    """A tool couldn't do what it was asked: `said` is the one sentence the model is told
    of it, and the person shown. Written by the tool, never quoting the call."""

    def __init__(self, said: str) -> None:
        super().__init__(said)
        self.said = said


@dataclass(frozen=True, slots=True)
class Ran:
    """What a tool gave."""

    told: str
    """What the model is told: text, which goes back to it as the call's result."""
    shown: Mapping[str, Any] = field(hash=False)
    """What is shown and kept of it: a small JSON object, a few hundred characters at the
    most, which the page draws. Never the text the model was told."""


class Tool(Protocol):
    """One tool: what a model is shown of it, and what runs it."""

    @property
    def spec(self) -> ToolSpec:
        """Its name, its description and the JSON Schema of its arguments, as a model is
        shown them."""
        ...

    async def run(self, arguments: Mapping[str, Any], *, now: datetime) -> Ran:
        """Run it with `arguments`, as a model gave them, made storable, at `now`. Raises
        `ToolError` when it can't do what was asked. A member of the arguments it doesn't
        know is passed over."""
        ...


class Toolbox:
    """The tools on offer, by name. Empty, it offers none, and a turn that asks for tools
    is asked without them."""

    def __init__(self, tools: Iterable[Tool] = ()) -> None:
        self._tools = {tool.spec.name: tool for tool in tools}

    def __bool__(self) -> bool:
        return bool(self._tools)

    def __iter__(self) -> Iterator[Tool]:
        return iter(self._tools.values())

    def get(self, name: str) -> Tool | None:
        """The tool called `name`, as a model calls it, or `None` when none is."""
        return self._tools.get(name)

    @property
    def specs(self) -> tuple[ToolSpec, ...]:
        """What a model is shown of each tool, in the order they were given."""
        return tuple(tool.spec for tool in self._tools.values())


NO_SUCH_ZONE = (
    "No time zone is called that. Name one as Europe/Istanbul is named, or leave it out for UTC."
)
"""What `current_time` says of a `timezone` it can't take: never what the model wrote."""


class CurrentTime:
    """`current_time`: the date and time now, in a time zone a model names by its IANA
    name, or in UTC. It needs no web, and reads `now`, never the clock.

    It tells the model, for example, `Monday, 14 December 2026, 14:36 in Asia/Tokyo
    (UTC+09:00)`, the weekday and the month in English, as the instructions write the
    day (`actio.chat.context.instructions`), and shows `{"time":
    "2026-12-14T14:36:00+09:00", "timezone": "Asia/Tokyo"}`. A `timezone` left out, or
    empty, is UTC; one that is no string, or that `zoneinfo.ZoneInfo` doesn't take for
    whatever reason, is its `ToolError`, `NO_SUCH_ZONE`. Any other member of the arguments
    is passed over."""

    spec = ToolSpec(
        name="current_time",
        description=(
            "Says the current date and time in a time zone. Use it when a question depends"
            " on what time it is now."
        ),
        parameters={
            "type": "object",
            "properties": {
                "timezone": {
                    "type": "string",
                    "description": (
                        "An IANA time zone name, such as Europe/Istanbul or America/New_York."
                        " Leave it out for UTC."
                    ),
                }
            },
        },
    )

    async def run(self, arguments: Mapping[str, Any], *, now: datetime) -> Ran:
        name, zone = _zone(arguments.get("timezone"))
        local = now.astimezone(zone)
        told = (
            f"{local:%A}, {local.day} {local:%B %Y}, {local:%H:%M} in {name} (UTC{_offset(local)})"
        )
        return Ran(told, {"time": local.isoformat(timespec="seconds"), "timezone": name})


def _zone(asked: object) -> tuple[str, tzinfo]:
    """The time zone a `timezone` names, with its name: UTC for none, or an empty one."""
    if asked is None or asked == "":
        return "UTC", UTC
    if not isinstance(asked, str):
        raise ToolError(NO_SUCH_ZONE)
    try:
        return asked, ZoneInfo(asked)
    # For whatever reason: a key it can't find, one that is a folder, a path that leads
    # elsewhere, one too long for a file's name, a character no file's name holds. Each
    # is another kind, and each says the same to the model.
    except Exception:  # noqa: BLE001
        raise ToolError(NO_SUCH_ZONE) from None


def _offset(local: datetime) -> str:
    """How far `local` is from UTC, as `+09:00` or `-05:00`."""
    offset = local.utcoffset()
    minutes = 0 if offset is None else int(offset.total_seconds()) // 60
    sign = "-" if minutes < 0 else "+"
    hours, minutes = divmod(abs(minutes), 60)
    return f"{sign}{hours:02d}:{minutes:02d}"


def shipped() -> Toolbox:
    """The tools a turn may offer, as Actio ships them: `current_time` alone."""
    return Toolbox([CurrentTime()])
