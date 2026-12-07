"""How long a ride took, as a rider types it."""

import re

PARTS = re.compile(r"(?:([0-9]+)h)?(?:([0-9]+)m)?(?:([0-9]+)s)?")


def parse_duration(text):
    """The seconds in a duration written as hours, minutes and seconds: "1h30m" is 5400.

    A duration is one to three parts, in this order: a whole number of hours and "h", a
    whole number of minutes and "m", a whole number of seconds and "s". Each part may be
    left out, but not all three: "45m", "2h", "1h5s" and "1h2m3s" are durations. Anything
    else raises ValueError: an empty text, a number without its letter ("90"), parts out
    of order ("5m1h"), a part twice ("1m2m"), another letter ("3d"), a sign ("-5m"),
    or spaces.
    """
    found = PARTS.fullmatch(text)
    if not text or found is None:
        raise ValueError(f"not a duration: {text!r}")
    hours, minutes, seconds = (int(part) if part else 0 for part in found.groups())
    return hours * 3600 + minutes * 60 + seconds
