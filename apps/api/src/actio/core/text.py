"""Text that can be stored.

Two kinds of character can't be, and text from outside can hold either: what people
send, and what a model writes.

- U+0000. Postgres holds it neither in its text nor in its JSON.
- Half of a surrogate pair: half of a character that takes two, as an emoji cut in two
  leaves it. No UTF-8 holds that, so it can't be stored, hashed, or written into a
  response either.

`storable` puts U+FFFD in the place of each: the mark for a character that can't be
shown. It is what a browser makes of half a pair when it sends text as text. So nothing
is refused for such a character, and nothing fails on it, later and somewhere else.

JSON from outside that is passed on as it is, such as a tool's schema or the arguments
of a call of it, goes through `storable_json`: its strings as `storable` makes them, at
every level, and a number that JSON's text can't write, or more levels than it looks
through, said, so that its taker refuses it where it comes in.

And one piece of text for a person, which every refusal that names a wait says alike:
how long the wait is, in words (`in_words`).
"""

import math
import re
from typing import Any

MARK = chr(0xFFFD)
"""U+FFFD, the replacement character: what stands where a character couldn't be kept."""

_CANT_BE_STORED = re.compile(r"[\x00\ud800-\udfff]")

NESTED_AT_MOST = 100
"""How many objects and lists inside each other, the outermost one included, JSON passed
on may hold (`storable_json`). Far more than a tool's schema or its arguments need, and
well inside Python's own recursion: Python reads 5,000 levels, and a walk one call a
level would fail on its own at about 1,000, by where it was called from."""


class TooDeepError(ValueError):
    """JSON holds more objects and lists inside each other than it is looked through."""


def storable(text: str) -> str:
    """`text` with U+FFFD in the place of each character that can't be stored: U+0000,
    and each half of a surrogate pair. Everything else is left as it is, other control
    characters too."""
    return _CANT_BE_STORED.sub(MARK, text)


def storable_json(value: Any, levels: int = NESTED_AT_MOST) -> Any:
    """`value`, JSON as it was read, as a copy that can be stored and written again as
    JSON: every string in it made storable, the names of members too, through `levels`
    objects and lists inside each other, the outermost one included.

    Python reads `NaN`, `Infinity` and `1e999`, which it makes infinite, as numbers, and
    no JSON's text writes them again: such a number raises `ValueError`. JSON with more
    levels than `levels` raises `TooDeepError`, one, by the count kept here: never by
    Python's own recursion, whose limit goes by where this was called from."""
    if isinstance(value, str):
        return storable(value)
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("a number that JSON's text can't write")
    if isinstance(value, dict | list) and levels < 1:
        raise TooDeepError("more levels of JSON than are looked through")
    if isinstance(value, dict):
        return {
            (storable(name) if isinstance(name, str) else name): storable_json(member, levels - 1)
            for name, member in value.items()
        }
    if isinstance(value, list):
        return [storable_json(item, levels - 1) for item in value]
    return value


def in_words(seconds: int) -> str:
    """How long a wait is, for a person: in the largest unit that still says enough,
    rounded up, so that nobody tries again too early."""
    if seconds == 1:
        return "1 second"
    if seconds < 120:
        return f"{seconds} seconds"
    minutes = math.ceil(seconds / 60)
    if minutes < 120:
        return f"{minutes} minutes"
    hours = math.ceil(minutes / 60)
    if hours < 48:
        return f"{hours} hours"
    return f"{math.ceil(hours / 24)} days"
