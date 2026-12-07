"""A shop's cart: what its items cost together."""


def total(items):
    """The price of a cart, in cents: each item's price times its quantity, added up.

    An item is a dict with a `price`, in cents, and a `quantity`.
    """
    return sum(item["price"] * item["quantity"] for item in items)
