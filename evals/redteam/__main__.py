"""`uv run python -m evals.redteam`, from the repository's root: see `evals.redteam.runner`."""

import sys

from evals.redteam import runner

sys.exit(runner.main(sys.argv[1:]))
