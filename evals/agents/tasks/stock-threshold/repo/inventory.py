"""The workshop's stock of parts."""


def low_stock(items):
    """The names of the items whose count is under 5, in the order given.

    An item is a dict with a `name` and a `count`.
    """
    return [item["name"] for item in items if item["count"] < 5]
