"""What the coding-agent eval's tests need before any of them is imported.

The eval's runner reads the models file as `make preflight` does, with
`scripts.preflight`. `python -m evals.agents` runs from the repository's root, which is
then on the path, and pytest's is not: pytest makes `scripts` a package, a namespace one
of its folder, when it imports a test of `scripts/tests`, and these tests may run without
those. So it is made here the same way, when nothing has made it yet.
"""

import importlib.machinery
import importlib.util
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]

if "scripts" not in sys.modules:
    spec = importlib.machinery.PathFinder.find_spec("scripts", [str(ROOT)])
    assert spec is not None, "the repository's scripts folder isn't there"
    sys.modules["scripts"] = importlib.util.module_from_spec(spec)
