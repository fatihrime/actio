"""The plans file: reading it, and what the rest of Actio asks of it."""

import logging
import tomllib
from datetime import UTC, datetime
from pathlib import Path

import pytest

from actio import catalog
from actio.usage import plans
from actio.usage.plans import Plans, PlansError, PlansFile, read_file
from actio_quota import Bucket, Fixed, Rates, Rolling

ROOT = Path(__file__).resolve().parents[3]
HOUR_MS = 3_600_000

GOOD = """
guests = "guest"
accounts = "free"
session_hours = 5
week_resets = "MON 00:00 Europe/Istanbul"
min_answer_tokens = 256

[prices.standard]
input = 250_000
output = 1_000_000
cached_input = 25_000

[prices.local]
input = 0
output = 0

[plans.guest]
title = "Guest"
session_credits = 25_000
week_credits = 100_000
answers_at_once = 2

[plans.free]
title = "Free"
session_credits = 100_000
week_credits = 600_000

[plans.staff]
title = "Staff"
"""


def written(tmp_path: Path, text: str) -> Path:
    path = tmp_path / "plans.toml"
    path.write_text(text)
    return path


def parsed(text: str) -> Plans:
    return Plans(PlansFile.model_validate(tomllib.loads(text)))


def ms(moment: datetime) -> int:
    return int(moment.timestamp() * 1000)


# --- The file -------------------------------------------------------------------------


FOLDERS = ["config", "deploy/e2e/config", "config/examples/free-cloud"]
OF = ["make up", "make e2e", "the example of free cloud models"]


@pytest.mark.parametrize("folder", FOLDERS, ids=OF)
def test_the_files_in_the_repository_price_the_models_beside_them(folder: str) -> None:
    """What `make up` and `make dev` start with, what `make e2e` starts with, and the
    example to copy over the first: in each folder, a models file and the plans file
    that goes with it."""
    offered = catalog.read_file(ROOT / folder / "models.toml").models

    loaded = plans.load(ROOT / folder / "plans.toml", models=offered)

    assert loaded.plan_for(is_guest=True, own_plan=None) != loaded.plan_for(
        is_guest=False, own_plan=None
    )
    assert loaded.price_of("standard").output > 0


def test_the_end_to_end_stack_has_a_limit_within_reach_and_a_model_that_costs_nothing() -> None:
    """What its tests of the usage limits count on (apps/web/e2e/usage.spec.ts): an
    account reaches its session's limit in a few questions, a guest never does, and
    one model is free to carry on with."""
    folder = ROOT / "deploy/e2e/config"
    offered = catalog.read_file(folder / "models.toml").models

    loaded = plans.load(folder / "plans.toml", models=offered)

    assert loaded.free_models() == ["local"]
    # The fake as a model sent back its calls' signatures costs what the default model
    # does: the test of a signature asks both the same loop (apps/web/e2e/gateway.spec.ts).
    assert loaded.price_of("signed") == loaded.price_of("standard")
    # So do the fake with fewer tokens a minute than a long question, which the default
    # model answers for (apps/web/e2e/room.spec.ts), and the fake that its test has refuse
    # with a wait (apps/web/e2e/own-wait.spec.ts): neither is offered at a limit, and the
    # cost their rows in the page's menu say is the default model's.
    assert loaded.price_of("narrow") == loaded.price_of("standard")
    assert loaded.price_of("throttled") == loaded.price_of("standard")
    # And so do the three a test has the fake fail under their names alone, which the
    # default model answers for (apps/web/e2e/breaker.spec.ts, own-wait.spec.ts,
    # stand-in.spec.ts).
    assert loaded.price_of("frail") == loaded.price_of("standard")
    assert loaded.price_of("limited") == loaded.price_of("standard")
    assert loaded.price_of("stuck") == loaded.price_of("standard")
    # And so does the one a test has the fake fail until its breaker opens, which nothing
    # stands in for (apps/web/e2e/breaker.spec.ts): its row says its cost after "Keeps
    # failing".
    assert loaded.price_of("lone") == loaded.price_of("standard")
    assert loaded.plan_for(is_guest=False, own_plan=None).session_credits == 500
    assert loaded.plan_for(is_guest=True, own_plan=None).session_credits == 100_000
    # A guest has two answers written at once, and a third is refused: turns.spec.ts.
    assert loaded.plan_for(is_guest=True, own_plan=None).answers_at_once == 2


def test_the_end_to_end_stack_lets_an_account_have_two_api_keys_and_a_guest_none() -> None:
    """What its test of the account's keys counts on (apps/web/e2e/keys.spec.ts): an
    account makes a key, and reaches its plan's number with the second."""
    folder = ROOT / "deploy/e2e/config"
    offered = catalog.read_file(folder / "models.toml").models

    loaded = plans.load(folder / "plans.toml", models=offered)

    assert loaded.plan_for(is_guest=False, own_plan=None).api_keys == 2
    assert loaded.plan_for(is_guest=True, own_plan=None).api_keys == 0


def test_the_end_to_end_stack_lets_a_key_ask_for_twenty_chat_completions_a_minute() -> None:
    """What its test of a key's pace counts on (apps/web/e2e/gateway.spec.ts): a key asks
    for 22 at once, and 20 are answered."""
    folder = ROOT / "deploy/e2e/config"
    offered = catalog.read_file(folder / "models.toml").models

    loaded = plans.load(folder / "plans.toml", models=offered)

    assert loaded.plan_for(is_guest=False, own_plan=None).key_requests_a_minute == 20
    assert loaded.plan_for(is_guest=True, own_plan=None).key_requests_a_minute is None


def test_the_end_to_end_stack_lets_a_key_have_twenty_completions_under_way_at_once() -> None:
    """What its tests of the pace and of the number count on (apps/web/e2e/gateway.spec.ts):
    as many chat completions as the pace lets through at once. Of the 22 the test of the
    pace asks at once, no more than the 20 past the pace are ever under way, so all of
    them are answered, and that test holds the pace alone. The test of the number has 20
    slow ones under way, and a 21st, which the pace lets through once its wait is over, is
    refused for the number. A number below the pace's 20 would have some of the test of
    the pace's refused for it, and each one above would take the test of the number
    another 3 s, a token of the pace, to reach."""
    folder = ROOT / "deploy/e2e/config"
    offered = catalog.read_file(folder / "models.toml").models

    loaded = plans.load(folder / "plans.toml", models=offered)

    free = loaded.plan_for(is_guest=False, own_plan=None)
    assert free.key_answers_at_once == 20
    assert free.key_answers_at_once == free.key_requests_a_minute
    assert loaded.plan_for(is_guest=True, own_plan=None).key_answers_at_once is None


def test_the_end_to_end_stack_lets_a_guest_keep_documents() -> None:
    """What its test of documents counts on (apps/web/e2e/documents.spec.ts): a guest
    uploads one and finds it listed with its plan's number, as people get."""
    folder = ROOT / "deploy/e2e/config"
    offered = catalog.read_file(folder / "models.toml").models

    loaded = plans.load(folder / "plans.toml", models=offered)

    assert loaded.plan_for(is_guest=True, own_plan=None).documents == 3
    assert loaded.plan_for(is_guest=False, own_plan=None).documents == 20


def test_the_end_to_end_stack_names_conversations_with_a_model_that_isnt_free() -> None:
    """Its tests see a title arrive (apps/web/e2e/sidebar.spec.ts), from the fake's model
    that says only what a question tells it to (test_catalog.py). A model that cost
    nothing would be offered at a usage limit, beside the one usage.spec.ts expects. It
    has the shipped price, which the stack's other models don't: its row in the page's
    menu of models says two numbers (apps/web/e2e/picker.spec.ts)."""
    folder = ROOT / "deploy/e2e/config"
    models = catalog.read_file(folder / "models.toml")

    loaded = plans.load(folder / "plans.toml", models=models.models)

    assert models.titles == "namer"
    assert "namer" not in loaded.free_models()
    assert loaded.price_of("namer").input > 0
    assert loaded.price_of("namer").output > 0
    assert loaded.price_of("namer") == Rates(250_000, 1_000_000, 25_000)
    assert loaded.price_of("namer") != loaded.price_of("standard")


@pytest.mark.parametrize("folder", FOLDERS, ids=OF)
def test_a_guest_has_two_answers_written_at_once_and_an_account_three(folder: str) -> None:
    offered = catalog.read_file(ROOT / folder / "models.toml").models

    loaded = plans.load(ROOT / folder / "plans.toml", models=offered)

    assert loaded.plan_for(is_guest=True, own_plan=None).answers_at_once == 2
    assert loaded.plan_for(is_guest=False, own_plan=None).answers_at_once == 3


@pytest.mark.parametrize(
    "folder",
    ["config", "config/examples/free-cloud"],
    ids=["make up", "the example of free cloud models"],
)
def test_the_shipped_files_have_a_plan_for_developers_that_no_account_has_by_itself(
    folder: str,
) -> None:
    """What `make plan email=… plan=dev` puts an account on: no limit of it is smaller
    than the accounts' plan's."""
    file = read_file(ROOT / folder / "plans.toml")
    loaded = Plans(file)

    dev = loaded.named("dev")
    accounts = loaded.plan_for(is_guest=False, own_plan=None)

    assert dev is not None
    assert "dev" not in (file.guests, file.accounts)
    assert dev.title == "Developer"
    # The one plan of the two files whose accounts may make API keys (ADR 0033).
    assert [(plan.name, plan.api_keys) for plan in map(loaded.named, loaded.names()) if plan] == [
        ("guest", 0),
        ("free", 0),
        ("dev", 10),
    ]
    # And so the one whose keys have a pace (ADR 0039): a chat completion a second.
    assert [
        (plan.name, plan.key_requests_a_minute)
        for plan in map(loaded.named, loaded.names())
        if plan
    ] == [("guest", None), ("free", None), ("dev", 60)]
    # And whose keys may each have four chat completions under way (ADR 0040), as many as
    # its account may have answers being written in the chat.
    assert [
        (plan.name, plan.key_answers_at_once) for plan in map(loaded.named, loaded.names()) if plan
    ] == [("guest", None), ("free", None), ("dev", 4)]
    assert dev.key_answers_at_once == dev.answers_at_once
    # And how many documents each may keep (ADR 0055): a guest a few, as many as a plan
    # may give on the plan for developers.
    assert [(plan.name, plan.documents) for plan in map(loaded.named, loaded.names()) if plan] == [
        ("guest", 3),
        ("free", 20),
        ("dev", plans.MAX_DOCUMENTS),
    ]
    # And whose accounts may open the inbox (ADR 0086): that plan's alone.
    assert [(plan.name, plan.inbox) for plan in map(loaded.named, loaded.names()) if plan] == [
        ("guest", False),
        ("free", False),
        ("dev", True),
    ]
    limits = [
        (dev.session_credits, accounts.session_credits),
        (dev.week_credits, accounts.week_credits),
        (dev.answers_at_once, accounts.answers_at_once),
    ]
    for its, theirs in limits:
        assert its is not None
        assert theirs is not None
        assert its >= theirs


def test_a_file_says_what_models_cost_and_what_each_plan_allows(tmp_path: Path) -> None:
    file = read_file(written(tmp_path, GOOD))

    assert (file.guests, file.accounts) == ("guest", "free")
    assert list(file.prices) == ["standard", "local"]
    assert file.prices["standard"].cached_input == 25_000
    assert file.prices["local"].cached_input is None
    assert file.plans["free"].week_credits == 600_000
    assert file.plans["staff"].session_credits is None
    assert file.plans["guest"].answers_at_once == 2
    assert file.plans["free"].answers_at_once is None  # as many as it asks for
    # Unlike the limits, a plan that says nothing of API keys gives none.
    assert [entry.api_keys for entry in file.plans.values()] == [0, 0, 0]
    assert [plan.api_keys for plan in map(Plans(file).named, file.plans) if plan] == [0, 0, 0]
    # As the limits: a plan that says nothing of a key's pace limits it in nothing.
    assert [entry.key_requests_a_minute for entry in file.plans.values()] == [None, None, None]
    paces = [plan.key_requests_a_minute for plan in map(Plans(file).named, file.plans) if plan]
    assert paces == [None, None, None]
    # And so for what a key may have under way at once.
    assert [entry.key_answers_at_once for entry in file.plans.values()] == [None, None, None]
    numbers = [plan.key_answers_at_once for plan in map(Plans(file).named, file.plans) if plan]
    assert numbers == [None, None, None]
    # As API keys: a plan that says nothing of documents lets an account keep none.
    assert [entry.documents for entry in file.plans.values()] == [0, 0, 0]
    assert [plan.documents for plan in map(Plans(file).named, file.plans) if plan] == [0, 0, 0]
    # And so for the inbox: a plan that says nothing of it doesn't open it.
    assert [entry.inbox for entry in file.plans.values()] == [False, False, False]
    opens = [plan.inbox for plan in map(Plans(file).named, file.plans) if plan]
    assert opens == [False, False, False]


@pytest.mark.parametrize(("written_as", "opens"), [("true", True), ("false", False)])
def test_a_plan_says_whether_an_account_may_open_the_inbox(
    tmp_path: Path, written_as: str, opens: bool
) -> None:
    """The plan it is written under alone."""
    file = read_file(
        written(tmp_path, GOOD.replace('title = "Staff"', f'title = "Staff"\ninbox = {written_as}'))
    )

    assert [plan.inbox for plan in map(Plans(file).named, file.plans) if plan] == [
        False,
        False,
        opens,
    ]


@pytest.mark.parametrize("documents", [0, 1, 100])
def test_a_plan_says_how_many_documents_an_account_may_keep(tmp_path: Path, documents: int) -> None:
    file = read_file(
        written(
            tmp_path, GOOD.replace('title = "Guest"', f'title = "Guest"\ndocuments = {documents}')
        )
    )

    guest = Plans(file).plan_for(is_guest=True, own_plan=None)

    assert guest.documents == documents


@pytest.mark.parametrize("keys", [0, 1, 100])
def test_a_plan_says_how_many_api_keys_an_account_may_have(tmp_path: Path, keys: int) -> None:
    file = read_file(
        written(tmp_path, GOOD.replace('title = "Staff"', f'title = "Staff"\napi_keys = {keys}'))
    )

    staff = Plans(file).named("staff")

    assert staff is not None
    assert staff.api_keys == keys


@pytest.mark.parametrize("pace", [1, 60, 600])
def test_a_plan_says_how_many_chat_completions_a_key_may_ask_for_in_a_minute(
    tmp_path: Path, pace: int
) -> None:
    """From 1 to 600. A plan that allows no keys may say it too: it is taken as it is."""
    file = read_file(
        written(
            tmp_path,
            GOOD.replace('title = "Staff"', f'title = "Staff"\nkey_requests_a_minute = {pace}'),
        )
    )

    staff = Plans(file).named("staff")

    assert staff is not None
    assert (staff.api_keys, staff.key_requests_a_minute) == (0, pace)


@pytest.mark.parametrize("number", [1, 4, 10_000])
def test_a_plan_says_how_many_chat_completions_a_key_may_have_under_way_at_once(
    tmp_path: Path, number: int
) -> None:
    """From 1, with no upper bound, as `answers_at_once` has none. A plan that allows no
    keys may say it too, and one larger than a pace could ever let in at once: it is
    taken as it is."""
    file = read_file(
        written(
            tmp_path,
            GOOD.replace(
                'title = "Staff"',
                f'title = "Staff"\nkey_requests_a_minute = 1\nkey_answers_at_once = {number}',
            ),
        )
    )

    staff = Plans(file).named("staff")

    assert staff is not None
    assert (staff.api_keys, staff.key_requests_a_minute, staff.key_answers_at_once) == (
        0,
        1,
        number,
    )


def test_a_missing_file_says_where_it_looked_and_how_to_point_elsewhere(tmp_path: Path) -> None:
    missing = tmp_path / "nowhere" / "plans.toml"

    with pytest.raises(PlansError) as failure:
        read_file(missing)

    assert str(failure.value).startswith(f"the plans file '{missing}' doesn't exist.")
    assert "ACTIO_PLANS_FILE" in str(failure.value)


def test_a_directory_in_the_files_place_says_so_and_how_to_point_elsewhere(tmp_path: Path) -> None:
    with pytest.raises(PlansError) as failure:
        read_file(tmp_path)

    assert str(failure.value).startswith(f"the plans file '{tmp_path}' is a directory, not a file.")
    assert "ACTIO_PLANS_FILE" in str(failure.value)


# Each mistake is the good file with one piece replaced, and what the error must mention.
MISTAKES = {
    "a plan for guests that isn't there": (
        'guests = "guest"',
        'guests = "visitor"',
        'guests = "visitor" is not one of the plans',
    ),
    "a plan for accounts that isn't there": (
        'accounts = "free"',
        'accounts = "pro"',
        'accounts = "pro" is not one of the plans',
    ),
    "a session longer than a week": ("session_hours = 5", "session_hours = 200", "session_hours"),
    "a week that starts over on no day": (
        '"MON 00:00 Europe/Istanbul"',
        '"00:00 Europe/Istanbul"',
        "week_resets: needs a day of the week",
    ),
    "a time zone nobody has": (
        "Europe/Istanbul",
        "Europe/Atlantis",
        "week_resets: no time zone is called 'Europe/Atlantis'",
    ),
    "a moment written loosely": (
        '"MON 00:00 Europe/Istanbul"',
        '"Monday at midnight"',
        "week_resets: must look like MON 00:00 Europe/Istanbul",
    ),
    "a price below nothing": ("input = 250_000", "input = -1", "prices.standard.input"),
    "a price nobody means": ("output = 1_000_000", "output = 1_000_000_000", "prices.standard"),
    "a cache that costs more than reading anew": (
        "cached_input = 25_000",
        "cached_input = 300_000",
        "prices.standard: cached_input must not be more than input",
    ),
    "a session that allows more than its week": (
        "session_credits = 25_000",
        "session_credits = 200_000",
        "plans.guest: session_credits must not be more than week_credits",
    ),
    "a misspelt setting": ("week_credits = 100_000", "weak_credits = 100_000", "weak_credits"),
    "credits written as a word": (
        "session_credits = 100_000",
        'session_credits = "plenty"',
        "plans.free.session_credits",
    ),
    "a name with a capital letter": ("[plans.staff]", "[plans.Staff]", "plans.Staff"),
    "a plan without a title": ('title = "Staff"', "", "plans.staff.title"),
    "an answer of no tokens": ("min_answer_tokens = 256", "min_answer_tokens = 0", "min_answer"),
    "no answers at once": (
        "answers_at_once = 2",
        "answers_at_once = 0",
        "plans.guest.answers_at_once",
    ),
    "fewer answers at once than none": (
        "answers_at_once = 2",
        "answers_at_once = -2",
        "plans.guest.answers_at_once",
    ),
    "answers at once written as a word": (
        "answers_at_once = 2",
        'answers_at_once = "two"',
        "plans.guest.answers_at_once",
    ),
    "fewer API keys than none": (
        'title = "Staff"',
        'title = "Staff"\napi_keys = -1',
        "plans.staff.api_keys",
    ),
    "more API keys than a plan may give": (
        'title = "Staff"',
        'title = "Staff"\napi_keys = 101',
        "plans.staff.api_keys",
    ),
    "API keys written as a word": (
        'title = "Staff"',
        'title = "Staff"\napi_keys = "ten"',
        "plans.staff.api_keys",
    ),
    "a key's pace of none a minute": (
        'title = "Staff"',
        'title = "Staff"\nkey_requests_a_minute = 0',
        "plans.staff.key_requests_a_minute",
    ),
    "a key's pace above what a plan may give": (
        'title = "Staff"',
        'title = "Staff"\nkey_requests_a_minute = 601',
        "plans.staff.key_requests_a_minute",
    ),
    "a key's pace below none": (
        'title = "Staff"',
        'title = "Staff"\nkey_requests_a_minute = -60',
        "plans.staff.key_requests_a_minute",
    ),
    "a key's pace in fractions": (
        'title = "Staff"',
        'title = "Staff"\nkey_requests_a_minute = 1.5',
        "plans.staff.key_requests_a_minute",
    ),
    "a key's pace written as a word": (
        'title = "Staff"',
        'title = "Staff"\nkey_requests_a_minute = "sixty"',
        "plans.staff.key_requests_a_minute",
    ),
    "a key's none at once": (
        'title = "Staff"',
        'title = "Staff"\nkey_answers_at_once = 0',
        "plans.staff.key_answers_at_once",
    ),
    "fewer at once for a key than none": (
        'title = "Staff"',
        'title = "Staff"\nkey_answers_at_once = -4',
        "plans.staff.key_answers_at_once",
    ),
    "a key's number at once in fractions": (
        'title = "Staff"',
        'title = "Staff"\nkey_answers_at_once = 2.5',
        "plans.staff.key_answers_at_once",
    ),
    "a key's number at once written as a word": (
        'title = "Staff"',
        'title = "Staff"\nkey_answers_at_once = "four"',
        "plans.staff.key_answers_at_once",
    ),
    "fewer documents than none": (
        'title = "Staff"',
        'title = "Staff"\ndocuments = -1',
        "plans.staff.documents",
    ),
    "more documents than a plan may give": (
        'title = "Staff"',
        'title = "Staff"\ndocuments = 101',
        "plans.staff.documents",
    ),
    "documents written as a word": (
        'title = "Staff"',
        'title = "Staff"\ndocuments = "three"',
        "plans.staff.documents",
    ),
    # A number as TOML writes one, and nothing else (ADR 0013, revision of 2026-11-30):
    # each of these was taken as the number it reads as.
    "a price in quotes": ("input = 250_000", 'input = "250000"', "prices.standard.input"),
    "a price written as a fraction": (
        "output = 1_000_000",
        "output = 1000000.0",
        "prices.standard.output",
    ),
    "a price of the cache that is a yes": (
        "cached_input = 25_000",
        "cached_input = true",
        "prices.standard.cached_input",
    ),
    "credits in quotes": (
        "session_credits = 25_000",
        'session_credits = "25000"',
        "plans.guest.session_credits",
    ),
    "credits written as a fraction": (
        "week_credits = 100_000",
        "week_credits = 100000.0",
        "plans.guest.week_credits",
    ),
    "answers at once in quotes": (
        "answers_at_once = 2",
        'answers_at_once = "2"',
        "plans.guest.answers_at_once",
    ),
    "answers at once written as a fraction": (
        "answers_at_once = 2",
        "answers_at_once = 2.0",
        "plans.guest.answers_at_once",
    ),
    "API keys in quotes": (
        'title = "Staff"',
        'title = "Staff"\napi_keys = "10"',
        "plans.staff.api_keys",
    ),
    "API keys that are a yes": (
        'title = "Staff"',
        'title = "Staff"\napi_keys = true',
        "plans.staff.api_keys",
    ),
    "a key's pace in quotes": (
        'title = "Staff"',
        'title = "Staff"\nkey_requests_a_minute = "60"',
        "plans.staff.key_requests_a_minute",
    ),
    "a key's pace written as a fraction": (
        'title = "Staff"',
        'title = "Staff"\nkey_requests_a_minute = 60.0',
        "plans.staff.key_requests_a_minute",
    ),
    "a key's number at once in quotes": (
        'title = "Staff"',
        'title = "Staff"\nkey_answers_at_once = "4"',
        "plans.staff.key_answers_at_once",
    ),
    "a key's number at once written as a fraction": (
        'title = "Staff"',
        'title = "Staff"\nkey_answers_at_once = 4.0',
        "plans.staff.key_answers_at_once",
    ),
    "documents in quotes": (
        'title = "Staff"',
        'title = "Staff"\ndocuments = "3"',
        "plans.staff.documents",
    ),
    "documents written as a fraction": (
        'title = "Staff"',
        'title = "Staff"\ndocuments = 3.0',
        "plans.staff.documents",
    ),
    "documents that are a yes": (
        'title = "Staff"',
        'title = "Staff"\ndocuments = true',
        "plans.staff.documents",
    ),
    # A true or a false as TOML writes one, and nothing else.
    "the inbox in quotes": (
        'title = "Staff"',
        'title = "Staff"\ninbox = "true"',
        "plans.staff.inbox",
    ),
    "the inbox as a number": (
        'title = "Staff"',
        'title = "Staff"\ninbox = 1',
        "plans.staff.inbox",
    ),
    "a session's hours in quotes": ("session_hours = 5", 'session_hours = "5"', "session_hours"),
    "a session's hours written as a fraction": (
        "session_hours = 5",
        "session_hours = 5.0",
        "session_hours",
    ),
    "the shortest answer in quotes": (
        "min_answer_tokens = 256",
        'min_answer_tokens = "256"',
        "min_answer_tokens",
    ),
    "the shortest answer written as a fraction": (
        "min_answer_tokens = 256",
        "min_answer_tokens = 256.0",
        "min_answer_tokens",
    ),
    "the same plan twice": ("[plans.staff]", "[plans.free]", "valid TOML"),
    "a line that stops half-way": ("session_hours = 5", "session_hours = ", "valid TOML"),
}


@pytest.mark.parametrize("mistake", MISTAKES)
def test_a_mistake_in_the_file_is_named(tmp_path: Path, mistake: str) -> None:
    right, wrong, fault = MISTAKES[mistake]
    assert right in GOOD
    path = written(tmp_path, GOOD.replace(right, wrong, 1))

    with pytest.raises(PlansError) as failure:
        read_file(path)

    assert str(path) in str(failure.value)
    assert fault in str(failure.value)
    assert "\n" not in str(failure.value)  # one line


@pytest.mark.parametrize("missing", ["[prices.standard]", "[plans.guest]"])
def test_a_file_without_prices_or_without_plans_says_so(tmp_path: Path, missing: str) -> None:
    path = written(tmp_path, GOOD.split(missing)[0])

    with pytest.raises(PlansError, match=missing[1:-1].split(".")[0]):
        read_file(path)


# --- Prices, checked against the models on offer --------------------------------------


def test_every_model_on_offer_needs_a_price(tmp_path: Path) -> None:
    path = written(tmp_path, GOOD)

    with pytest.raises(PlansError) as failure:
        plans.load(path, models=["standard", "local", "smart"])

    assert str(failure.value) == (
        f'{path}: prices: the model "smart" is on offer and has no price. '
        "Add [prices.smart]; input = 0 and output = 0 make it free"
    )


def test_a_price_for_a_model_that_is_not_on_offer_is_taken_for_a_misspelt_name(
    tmp_path: Path,
) -> None:
    path = written(tmp_path, GOOD)

    with pytest.raises(PlansError) as failure:
        plans.load(path, models=["standard"])

    assert str(failure.value) == f'{path}: prices.local: no model on offer is called "local"'


def test_a_file_that_prices_exactly_the_models_on_offer_loads(tmp_path: Path) -> None:
    loaded = plans.load(written(tmp_path, GOOD), models=["local", "standard"])

    assert loaded.price_of("standard") == Rates(250_000, 1_000_000, 25_000)
    assert loaded.price_of("local") == Rates(0, 0)
    assert loaded.min_answer_tokens == 256


def test_only_a_model_that_costs_nothing_to_read_and_to_write_is_free() -> None:
    reads_for_free = GOOD.replace("input = 250_000", "input = 0").replace(
        "cached_input = 25_000\n", ""
    )

    assert parsed(GOOD).free_models() == ["local"]
    assert parsed(reads_for_free).free_models() == ["local"]


def test_asking_the_price_of_a_model_without_one_is_an_error_not_a_free_ride() -> None:
    with pytest.raises(PlansError, match='"smart" has no price'):
        parsed(GOOD).price_of("smart")


# --- Plans and their windows ----------------------------------------------------------


def test_a_guest_has_one_plan_and_an_account_another() -> None:
    loaded = parsed(GOOD)

    guest, account = (
        loaded.plan_for(is_guest=True, own_plan=None),
        loaded.plan_for(is_guest=False, own_plan=None),
    )

    assert (guest.name, guest.title, guest.session_credits) == ("guest", "Guest", 25_000)
    assert (account.name, account.title, account.week_credits) == ("free", "Free", 600_000)
    assert (guest.answers_at_once, account.answers_at_once) == (2, None)


def test_an_account_on_a_plan_of_its_own_has_it_and_a_guest_never_does(
    caplog: pytest.LogCaptureFixture,
) -> None:
    loaded = parsed(GOOD)
    caplog.set_level(logging.WARNING, logger="actio.usage.plans")

    had = [
        loaded.plan_for(is_guest=False, own_plan="staff"),
        loaded.plan_for(is_guest=False, own_plan=None),
        loaded.plan_for(is_guest=True, own_plan="staff"),
        loaded.plan_for(is_guest=True, own_plan="gold"),
    ]

    assert [plan.name for plan in had] == ["staff", "free", "guest", "guest"]
    assert had[0] == loaded.named("staff")
    assert caplog.records == []  # nothing to say of a plan the file has, nor of a guest


def test_an_account_on_a_plan_the_file_does_not_have_has_the_accounts_plan_and_the_log_says_so(
    caplog: pytest.LogCaptureFixture,
) -> None:
    """As after the file was changed, and the account's row was not: no error, and no
    account named. Once for each such name, for as long as the plans live: an API that
    starts again reads them anew, and says it anew."""
    loaded = parsed(GOOD)
    caplog.set_level(logging.WARNING, logger="actio.usage.plans")

    had = [
        loaded.plan_for(is_guest=False, own_plan=name)
        for name in ("gold", "gold", "silver", "gold", "silver")
    ]
    read_anew = parsed(GOOD).plan_for(is_guest=False, own_plan="gold")

    assert {plan.name for plan in [*had, read_anew]} == {"free"}

    def missing(name: str) -> tuple[int, str]:
        return (
            logging.WARNING,
            f'an account is on the plan "{name}", which the plans file doesn\'t have: it has'
            f' "free" instead, the plan the file names for accounts, and so does any other'
            f' account on "{name}"',
        )

    said = [(r.levelno, r.getMessage()) for r in caplog.records if r.name == "actio.usage.plans"]
    assert said == [missing("gold"), missing("silver"), missing("gold")]


def test_a_plan_is_found_by_the_name_the_file_gives_it() -> None:
    loaded = parsed(GOOD)

    assert loaded.names() == ["guest", "free", "staff"]
    assert loaded.named("free") == loaded.plan_for(is_guest=False, own_plan=None)
    assert loaded.named("gold") is None


def test_a_plan_has_a_session_that_opens_when_used_and_a_week_by_the_calendar() -> None:
    loaded = parsed(GOOD)
    tuesday_noon = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)
    # Monday 00:00 in Istanbul is Sunday 21:00 in UTC: Istanbul is three hours ahead.
    week = Fixed(
        ms(datetime(2026, 11, 8, 21, 0, tzinfo=UTC)), ms(datetime(2026, 11, 15, 21, 0, tzinfo=UTC))
    )

    windows = loaded.windows(loaded.plan_for(is_guest=True, own_plan=None), now_ms=ms(tuesday_noon))

    assert windows == [
        Bucket("session", 25_000, Rolling(5 * HOUR_MS)),
        Bucket("week", 100_000, week),
    ]


def test_the_week_starts_over_at_the_moment_the_file_names() -> None:
    loaded = parsed(GOOD)
    guest = loaded.plan_for(is_guest=True, own_plan=None)
    reset = datetime(2026, 11, 15, 21, 0, tzinfo=UTC)

    [_, before] = loaded.windows(guest, now_ms=ms(reset) - 1)
    [_, after] = loaded.windows(guest, now_ms=ms(reset))

    assert isinstance(before.window, Fixed)
    assert isinstance(after.window, Fixed)
    assert before.window.end_ms == after.window.start_ms == ms(reset)


def test_a_plan_limits_only_the_windows_it_names() -> None:
    weekly_only = GOOD.replace("session_credits = 100_000\n", "")
    loaded = parsed(weekly_only.replace('accounts = "free"', 'accounts = "staff"'))
    now = ms(datetime(2026, 11, 10, 12, 0, tzinfo=UTC))

    assert (
        loaded.windows(loaded.plan_for(is_guest=False, own_plan=None), now_ms=now) == []
    )  # staff: no limits
    [week] = parsed(weekly_only).windows(
        parsed(weekly_only).plan_for(is_guest=False, own_plan=None), now_ms=now
    )
    assert (week.name, week.limit) == ("week", 600_000)
