"""Errors, whoever raises them, come out in one format (RFC 9457)."""

import httpx
import pytest
from fastapi import FastAPI

from actio.api import problems
from actio.api.problems import Problem
from actio.core.ids import new_id

pytestmark = pytest.mark.anyio

PROBLEM = "application/problem+json"


async def test_an_unknown_path_is_a_problem_document(client: httpx.AsyncClient) -> None:
    response = await client.get("/api/no-such-thing")

    assert response.status_code == 404
    assert response.headers["content-type"] == PROBLEM
    assert response.json() == {
        "type": "about:blank",
        "title": "Not Found",
        "status": 404,
        "detail": "Not Found",
    }


async def test_a_wrong_method_says_which_ones_work(client: httpx.AsyncClient) -> None:
    response = await client.post("/api/healthz")

    assert response.status_code == 405
    assert response.headers["content-type"] == PROBLEM
    assert response.headers["allow"] == "GET"
    assert response.json()["title"] == "Method Not Allowed"


@pytest.fixture
async def toy() -> httpx.AsyncClient:
    """A tiny app with the error format installed, to raise each kind of error on demand."""
    app = FastAPI()
    problems.install(app)

    @app.get("/items/{number}")
    async def item(number: int) -> dict[str, int]:
        if number == 13:
            raise Problem(409, "Item 13 is taken.", item=13)
        if number == 99:
            raise Problem(
                429, "Too fast.", headers={"Retry-After": "7"}, limit="turn_pace", retry_after=7
            )
        return {"number": number}

    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://toy")


async def test_an_invalid_request_lists_what_is_wrong_and_where(toy: httpx.AsyncClient) -> None:
    async with toy:
        response = await toy.get("/items/many")

    assert response.status_code == 422
    assert response.headers["content-type"] == PROBLEM
    body = response.json()
    assert (body["title"], body["detail"]) == (
        "Unprocessable Content",
        "The request doesn't have the expected form.",
    )
    assert [error["where"] for error in body["errors"]] == ["path.number"]


async def test_an_invalid_request_lists_its_first_twenty_mistakes(api: httpx.AsyncClient) -> None:
    """A body can be all mistakes, a hundred thousand of them: twenty say what is wrong."""
    assert (await api.post("/api/session/guest")).status_code == 201
    unknown = [f"unknown_{number}" for number in range(21)]

    response = await api.post(
        f"/api/conversations/{new_id()}/turns",
        json={"answer_to": str(new_id())} | dict.fromkeys(unknown),
    )

    assert response.status_code == 422
    assert [error["where"] for error in response.json()["errors"]] == [
        f"body.{name}" for name in unknown[:20]
    ]


async def test_a_problem_raised_in_a_route_keeps_its_extra_members(toy: httpx.AsyncClient) -> None:
    async with toy:
        response = await toy.get("/items/13")

    assert response.status_code == 409
    assert response.json() == {
        "type": "about:blank",
        "title": "Conflict",
        "status": 409,
        "detail": "Item 13 is taken.",
        "item": 13,
    }


async def test_a_problem_can_carry_response_headers(toy: httpx.AsyncClient) -> None:
    async with toy:
        response = await toy.get("/items/99")

    assert response.status_code == 429
    assert response.headers["content-type"] == PROBLEM
    assert response.headers["retry-after"] == "7"
    assert response.json() == {
        "type": "about:blank",
        "title": "Too Many Requests",
        "status": 429,
        "detail": "Too fast.",
        "retry_after": 7,
    }
