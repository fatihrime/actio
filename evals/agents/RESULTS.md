## Results

Written by the eval's runner from its files in `evals/agents/results/`, a section for each model. Each task was run once by each agent, and passed when its hidden tests passed on the files the agent left. Seconds, requests and credits are the median over an agent's tasks, and the credits in all are its tasks' together.

### `standard`: Qwen 3.5 4B (`qwen3.5:4b-q4_K_M`, a window of 8,192 tokens)

Run on 2026-12-07 (UTC), on Darwin arm64, with 300 s for each task. Noted: M1 Pro, 16 GB, Ollama 0.40.

| Agent | Version | Recipe | Passed | Seconds | Requests | Credits | Credits in all |
|---|---|---|---|---|---|---|---|
| Claude Code | 2.1.337 (Claude Code) | small | 6 of 8 | 60.0 | 7 | 3,027.5 | 41,018 |
| Aider | aider 0.86.2 | small | 7 of 8 | 20.2 | 2 | 899 | 7,685 |
| Continue | 1.5.47 | small | 6 of 8 | 30.6 | 6 | 1,930.5 | 25,366 |
| Cline | 3.0.76 | small | 5 of 8 | 88.1 | 11.5 | 5,920.5 | 53,987 |
| Codex | codex-cli 0.174.0 | small | 5 of 8 | 166.1 | 20 | 10,454 | 83,668 |

| Task | Claude Code | Aider | Continue | Cline | Codex |
|---|---|---|---|---|---|
| `cart-total` | pass | pass | pass | pass | pass |
| `discount-boundary` | pass | pass | pass | fail | pass |
| `free-slots` | timeout | pass | pass | pass | timeout |
| `median-report` | pass | pass | pass | pass | pass |
| `parse-duration` | fail | fail | fail | fail | timeout |
| `slug` | pass | pass | pass | fail | pass |
| `split-row` | pass | pass | fail | pass | timeout |
| `stock-threshold` | pass | pass | pass | pass | pass |
