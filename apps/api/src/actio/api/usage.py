"""The route that says how much of its usage limits an account has used, and what the
developer gateway's answers say of it in their headers.

`GET /api/usage` answers with the caller's plan and its windows: the session, which
opens with the first question and lasts some hours, and the week. What a question may
cost, and when it is refused, is decided where turns start (`actio.chat.starting`);
this only reads. It says too whether the caller may open the inbox, which the page shows
its link by: who may is the inbox's own routes' to decide (`actio.api.inbox`), by the
function asked here (ADR 0088).

A chat completion, a message and a response say the same of the account whose key asked,
in headers of Actio's own, the same in every form (`usage_headers`, ADR 0049): each window as it
stands when the answer's headers are written, and what the request cost, where it had
ended by then.
"""

from collections.abc import Sequence
from datetime import datetime
from typing import Literal

from fastapi import APIRouter

from actio.api.anthropic_format import reset_at
from actio.api.dependencies import (
    NO_SESSION,
    CurrentPrincipal,
    Database,
    Now,
    Usage,
    inbox_allowed,
)
from actio.api.described import Described
from actio.api.problems import Problem
from actio.usage.limits import Account, UsageUnavailableError, Window

router = APIRouter(tags=["usage"], responses=NO_SESSION)

UNAVAILABLE = "Usage can't be counted right now. Try again in a moment."


class PlanOut(Described):
    id: str
    title: str
    """What to call it, such as `Free`."""


class WindowOut(Described):
    """One limit: so many credits, until the window starts over."""

    name: Literal["session", "week"]
    limit: int
    """How many credits the window allows."""
    used: int
    """How many are used up. It can pass `limit` by a little: an answer is counted for
    what it really used, which is known only when it has been written."""
    reserved: int
    """How many are held for answers that are being written right now. They are not
    available either, until those answers end and are counted."""
    resets_at: datetime | None
    """When the window starts over, with nothing used. Empty for a session that isn't
    open: the next question that costs something opens it."""


class UsageOut(Described):
    plan: PlanOut
    windows: list[WindowOut]
    """The limits of the plan, each of which a question has to fit in. A plan without
    limits has none."""
    inbox: bool
    """Whether you may open the inbox, the chats of the installation's channels that asked
    for a person (`GET /api/inbox`): an account whose plan includes it may, a guest never.
    It is as your plan is now: a change of plan holds from the next request."""


@router.get(
    "/api/usage",
    responses={503: {"description": "Usage can't be read right now."}},
)
async def get_usage(principal: CurrentPrincipal, db: Database, usage: Usage, now: Now) -> UsageOut:
    """Your plan, and how much of each of its limits you have used."""
    account = Account(principal.user_id, is_guest=principal.is_guest, own_plan=principal.own_plan)
    try:
        status = await usage.status(db, account, now=now)
    except UsageUnavailableError:
        raise Problem(503, UNAVAILABLE) from None
    _, inbox = inbox_allowed(usage.plans, is_guest=principal.is_guest, own_plan=principal.own_plan)
    return UsageOut(
        plan=PlanOut(id=status.plan.name, title=status.plan.title),
        windows=[
            WindowOut(
                name=window.name,
                limit=window.limit,
                used=window.used,
                reserved=window.reserved,
                resets_at=window.resets_at,
            )
            for window in status.windows
        ],
        inbox=inbox,
    )


# --- An account's usage, in the headers of the gateway's answers ----------------------


def usage_headers(windows: Sequence[Window] | None, *, cost: int | None) -> dict[str, str]:
    """What an answer of the developer gateway's says of its account's usage, in headers
    of Actio's own, by the same names on a chat completion, a message and a response (ADR
    0049).

    For each window of the plan, by its name, `session` or `week`: `x-usage-<name>-limit`,
    the credits it allows; `x-usage-<name>-remaining`, what a new request could still
    hold, the limit less what is used and what is held, never under 0; and
    `x-usage-<name>-reset`, the moment it starts over, in RFC 3339, in UTC, at whole
    seconds rounded up (`reset_at`), left out for a session that isn't open. None for a
    plan that states no window, or for `windows` that couldn't be read (`None`).

    And `x-usage-cost`, the credits the request was counted for, `0` for one that cost
    nothing, where `cost` is known: left out for `None`.

    No header of tokens: these are credits by a window of hours or a week, where the
    headers of tokens of OpenAI's form and Anthropic's mean tokens a minute to the tools
    that read them."""
    said: dict[str, str] = {}
    for window in windows or ():
        said[f"x-usage-{window.name}-limit"] = str(window.limit)
        said[f"x-usage-{window.name}-remaining"] = str(window.remaining)
        if window.resets_at is not None:
            said[f"x-usage-{window.name}-reset"] = reset_at(window.resets_at)
    if cost is not None:
        said["x-usage-cost"] = str(cost)
    return said
