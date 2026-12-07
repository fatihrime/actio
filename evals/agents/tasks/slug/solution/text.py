"""The titles of the shop's pages, made into the last part of their addresses."""

import re


def slug(title):
    """The title as a slug, the last part of its page's address.

    The rule: the title in lower case; only the letters a to z and the digits 0 to 9 are
    kept; every run of other characters becomes one hyphen; no hyphen at the start or the
    end; and if nothing is left, "untitled".

    "Gravel Bikes" is "gravel-bikes", "  Tyres & Tubes!  " is "tyres-tubes",
    "Café Racer" is "caf-racer", "29er Wheels" is "29er-wheels", and "???" is "untitled".
    """
    return re.sub(r"[^a-z0-9]+", "-", title.lower()).strip("-") or "untitled"
