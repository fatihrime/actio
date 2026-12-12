"""`uv run python -m evals.retrieval`, from the repository's root: see `evals.retrieval.runner`."""

import sys

from evals.retrieval import runner

sys.exit(runner.main(sys.argv[1:]))
