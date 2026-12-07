"""The workshop's stock of parts."""


def low_stock(items, threshold=5):
    """The names of the items whose count is under the threshold, in the order given.

    An item is a dict with a `name` and a `count`.
    """
    return [item["name"] for item in items if item["count"] < threshold]
