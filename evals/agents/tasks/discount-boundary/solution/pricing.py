"""What an order of the shop's parts costs, with a discount for a larger order."""


def discount(quantity):
    """The percent taken off an order by how many of an item it holds, a whole number:
    0 under 10, 10 from 10 on, and 20 from 50 on."""
    if quantity >= 50:
        return 20
    if quantity >= 10:
        return 10
    return 0


def price(unit_cents, quantity):
    """The order's price in whole cents:
    unit_cents * quantity * (100 - discount(quantity)) // 100."""
    return unit_cents * quantity * (100 - discount(quantity)) // 100
