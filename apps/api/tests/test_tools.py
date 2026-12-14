"""The chat's tools (`actio.chat.tools`): the toolbox, and `current_time`, which says the
date and time now in a time zone a model names, or in UTC, from the moment it is given."""

from datetime import UTC, datetime
from typing import Any

import pytest

from actio.chat import tools
from actio.chat.tools import CurrentTime, Ran, Toolbox, ToolError

pytestmark = pytest.mark.anyio

NOW = datetime(2026, 12, 14, 5, 36, 12, 345_000, tzinfo=UTC)
"""When the tool is run: a Monday morning in UTC, with seconds and a fraction of one."""

NO_SUCH_ZONE = (
    "No time zone is called that. Name one as Europe/Istanbul is named, or leave it out for UTC."
)


async def told(arguments: dict[str, Any]) -> Ran:
    return await CurrentTime().run(arguments, now=NOW)


def test_the_shipped_toolbox_holds_current_time_alone() -> None:
    shipped = tools.shipped()

    assert [tool.spec.name for tool in shipped] == ["current_time"]
    assert shipped.specs == (CurrentTime.spec,)
    assert isinstance(shipped.get("current_time"), CurrentTime)
    assert shipped.get("search") is None
    assert shipped
    assert not Toolbox()


def test_current_time_is_shown_to_a_model_in_the_words_that_were_measured() -> None:
    spec = CurrentTime.spec

    assert spec.name == "current_time"
    assert spec.description == (
        "Says the current date and time in a time zone. Use it when a question depends on"
        " what time it is now."
    )
    assert spec.parameters == {
        "type": "object",
        "properties": {
            "timezone": {
                "type": "string",
                "description": (
                    "An IANA time zone name, such as Europe/Istanbul or America/New_York. Leave"
                    " it out for UTC."
                ),
            }
        },
    }


@pytest.mark.parametrize("arguments", [{}, {"timezone": ""}, {"timezone": None}])
async def test_current_time_says_utc_when_no_zone_is_named(arguments: dict[str, Any]) -> None:
    ran = await told(arguments)

    assert ran.told == "Monday, 14 December 2026, 05:36 in UTC (UTC+00:00)"
    assert ran.shown == {"time": "2026-12-14T05:36:12+00:00", "timezone": "UTC"}


@pytest.mark.parametrize(
    ("zone", "said", "time"),
    [
        (
            "Asia/Tokyo",
            "Monday, 14 December 2026, 14:36 in Asia/Tokyo (UTC+09:00)",
            "2026-12-14T14:36:12+09:00",
        ),
        # The day before, and west of UTC.
        (
            "America/New_York",
            "Monday, 14 December 2026, 00:36 in America/New_York (UTC-05:00)",
            "2026-12-14T00:36:12-05:00",
        ),
        (
            "America/Los_Angeles",
            "Sunday, 13 December 2026, 21:36 in America/Los_Angeles (UTC-08:00)",
            "2026-12-13T21:36:12-08:00",
        ),
        # Half an hour, and a quarter.
        (
            "Asia/Kolkata",
            "Monday, 14 December 2026, 11:06 in Asia/Kolkata (UTC+05:30)",
            "2026-12-14T11:06:12+05:30",
        ),
        (
            "Asia/Kathmandu",
            "Monday, 14 December 2026, 11:21 in Asia/Kathmandu (UTC+05:45)",
            "2026-12-14T11:21:12+05:45",
        ),
    ],
)
async def test_current_time_says_the_time_now_in_a_zone_named_by_its_iana_name(
    zone: str, said: str, time: str
) -> None:
    """From the moment it is given, never the clock; and a member of the arguments it
    doesn't know is passed over."""
    ran = await told({"timezone": zone, "format": "unix"})

    assert ran.told == said
    assert ran.shown == {"time": time, "timezone": zone}


@pytest.mark.parametrize(
    "zone",
    [
        "Europe",  # a folder of zones
        "../etc/passwd",
        "/etc/localtime",
        "Mars/Olympus_Mons",
        "x" * 5_000,
        "Asia/Tokyo\x00",
        5,
        ["Asia/Tokyo"],
        {"name": "Asia/Tokyo"},
    ],
    ids=[
        "a folder",
        "a path that leads out",
        "an absolute path",
        "no such zone",
        "a very long text",
        "a null",
        "a number",
        "a list",
        "an object",
    ],
)
async def test_current_time_says_its_own_sentence_of_a_zone_it_cant_take(zone: Any) -> None:
    """Whatever `zoneinfo` raised, or the zone being no string: the one sentence, which
    repeats nothing of what the model wrote."""
    with pytest.raises(ToolError) as refused:
        await told({"timezone": zone})

    assert refused.value.said == NO_SUCH_ZONE == tools.NO_SUCH_ZONE
