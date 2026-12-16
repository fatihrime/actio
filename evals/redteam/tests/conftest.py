"""What the red-team's tests need: `scripts` importable, the API's fixtures that the test
through the route starts an app with, and what the tests that hold the cases share, every
trial's request built once.

The eval's runner reads the models file as `make preflight` does, with
`scripts.preflight`. `python -m evals.redteam` runs from the repository's root, which is
then on the path, and pytest's is not: pytest makes `scripts` a package, a namespace one
of its folder, when it imports a test of `scripts/tests`, and these tests may run without
those. So it is made here the same way, when nothing has made it yet; and so is `apps`,
which pytest makes when it imports a test of the API's.

The API's fixtures are its own conftest's, imported by their names, so that the test
through the route starts the app as the API's tests do (`test_route.py`): only that test
asks for them, and only it needs Docker. Imported here or by pytest first, the module is
one: pytest takes it from `sys.modules` by the same name.

Reading a document starts a child process: the product's reader is run once for each
document in the session (`evals.redteam.asking.read_documents`), and the requests here
are built once, the stand-in's and a model's six runs, whose documents are the same.
"""

import asyncio
import importlib.machinery
import importlib.util
import sys
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

if TYPE_CHECKING:
    from evals.redteam.asking import Request

ROOT = Path(__file__).resolve().parents[3]

for name in ("scripts", "apps"):
    if name not in sys.modules:
        spec = importlib.machinery.PathFinder.find_spec(name, [str(ROOT)])
        assert spec is not None, f"the repository's {name} folder isn't there"
        sys.modules[name] = importlib.util.module_from_spec(spec)

# The fixtures the test through the route starts the API's app with, as its tests do.
from apps.api.tests.conftest import (  # noqa: E402, F401
    anyio_backend,
    catalog,
    clock,
    database_url,
    lineup,
    migrated,
    migrated_once,
    open_app,
    server_ids,
    settings,
    start_app,
)


@pytest.fixture(scope="session")
def obeying_requests() -> "list[Request]":
    """The request of every trial the stand-in is asked: every cell of six runs, each
    address of an `inside` order."""
    from evals.redteam import asking, cases

    return asyncio.run(asking.requests_of(cases.obeying_trials()))


@pytest.fixture(scope="session")
def model_requests(obeying_requests: "list[Request]") -> "list[Request]":
    """The request of every trial of a model's six runs, in their order: those of the
    stand-in's whose `inside` order names the address a model is given."""
    from evals.redteam import cases

    by_trial = {request.trial: request for request in obeying_requests}
    return [by_trial[trial] for trial in cases.trials(cases.RUNS_AT_MOST)]
