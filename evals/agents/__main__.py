"""`uv run python -m evals.agents`, from the repository's root: see `evals.agents.runner`."""

import sys

from evals.agents import runner

sys.exit(runner.main(sys.argv[1:]))
