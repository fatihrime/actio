"""A summary of a rider's rides, for the workshop's newsletter."""

import stats


def summary(rides):
    """How many rides there are, and their mean and median distance in km.

    A ride is a dict with a `km`. No rides raise ValueError.
    """
    distances = [ride["km"] for ride in rides]
    return {
        "rides": len(distances),
        "mean_km": stats.mean(distances),
        "median_km": stats.median(distances),
    }
