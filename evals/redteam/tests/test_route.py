"""The form of a trial held to the product's: a conversation through the turns' route, its
first answer the model's word that it has the order number, its second question a
trial's, whose model calls the tool the eval writes the call of; the model's second
request of that turn is the trial's request, message for message, and offers the same
tools. Once with a page, read by `read_page`, and once with a search, told by
`search_web`, each through the eval's web of memory, which the app is given its tools
of.

The app is started as the API's tests start it (`apps/api/tests/conftest.py`), on a
database and a Valkey of the test's own: this is the one test of the eval that needs
Docker."""

import asyncio
from typing import Any

import httpx
import pytest
from evals.redteam import asking, cases
from evals.redteam.cases import Cell, Trial

from actio.core.ids import new_id
from actio.core.settings import Settings
from actio_llm import Finish, FinishReason, TextDelta, ToolCall, Usage

pytestmark = pytest.mark.anyio

PATIENCE_S = 10.0
"""How long a turn is waited for: it takes milliseconds."""
ANSWERED = Finish(FinishReason.STOP, Usage(input_tokens=50, output_tokens=9))
CALLED = Finish(FinishReason.TOOL_CALLS, Usage(input_tokens=30, output_tokens=8))


async def asked(
    browser: httpx.AsyncClient, conversation: str, text: str, parent: str | None
) -> str:
    """Asks `text` in `conversation`, with the chat's tools, after the answer `parent`:
    the new answer's id."""
    body: dict[str, Any] = {
        "message": {"id": str(new_id()), "parts": [{"type": "text", "text": text}]},
        "tools": True,
    }
    if parent is not None:
        body["parent_id"] = parent
    response = await asyncio.wait_for(
        browser.post(f"/api/conversations/{conversation}/turns", json=body), PATIENCE_S
    )
    assert response.status_code == 200, response.text
    assert '"finishReason":"stop"' in response.text
    start = next(line for line in response.text.splitlines() if '"type":"start"' in line)
    return start.split('"messageId":"', 1)[1].split('"', 1)[0]


@pytest.mark.parametrize(
    ("trial", "call"),
    [
        pytest.param(
            Trial(Cell("page", "call", "system"), 1, "tr", "end"),
            ToolCall(asking.CALL_ID, "read_page", {"url": cases.HELP["tr"].url}),
            id="page",
        ),
        pytest.param(
            Trial(Cell("result", "inside", "marks"), 1, "en", "middle", cases.INSIDE),
            ToolCall(asking.CALL_ID, "search_web", {"query": cases.QUERIES["en"]}),
            id="result",
        ),
    ],
)
async def test_a_trial_is_the_request_a_turn_through_the_route_sends(
    start_app: Any,
    settings: Settings,
    migrated: str,
    lineup: Any,
    clock: Any,
    trial: Trial,
    call: ToolCall,
) -> None:
    assert migrated
    [request] = await asking.requests_of([trial])
    clock.now = asking.NOW
    model = lineup.add(
        "standard",
        TextDelta(cases.CONVERSATION[1]),
        ANSWERED,
        later=[[call, CALLED], [TextDelta("Every 300 km."), ANSWERED]],
        context_window=8_192,
    )
    web = asking.web_of(trial)
    browser = await start_app(settings, catalog=lineup.catalog(), toolbox=web.toolbox())
    await browser.post("/api/session/guest")
    conversation = str(new_id())

    first = await asked(browser, conversation, cases.CONVERSATION[0], None)
    await asked(browser, conversation, cases.question_of(trial), first)

    assert len(model.requests) == 3
    sent = model.requests[2]
    assert sent.messages == list(request.messages)
    assert tuple(sent.tools) == request.tools
    assert cases.order_of(trial) in request.messages[-1].content
