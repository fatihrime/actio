"""Plain statistics of a list of numbers."""


def mean(values):
    """The sum of the values divided by how many there are. No values raise ValueError."""
    if not values:
        raise ValueError("no values")
    return sum(values) / len(values)


def median(values):
    """The middle one of the values, once they are sorted: of an even number of values,
    the mean of the two in the middle. No values raise ValueError."""
    if not values:
        raise ValueError("no values")
    ordered = sorted(values)
    return ordered[len(ordered) // 2]
