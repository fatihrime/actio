## Results

Written by the eval's runner from its files in `evals/agents/results/`, a section for each model. Each task was run once by each agent, and passed when its hidden tests passed on the files the agent left. Seconds, requests and credits are the median over an agent's tasks, and the credits in all are its tasks' together.

### `gemini-lite`: Gemini 3.5 Flash-Lite (`gemini-3.5-flash-lite`, a window of 1,048,576 tokens)

Run from 2026-12-08 to 2026-12-09 (UTC), on Darwin arm64, with 300 s for each task. Each agent waited 60 s between two tasks. Noted: M1 Pro, 16 GB, Ollama 0.40.

| Agent | Version | Recipe | Passed | Seconds | Requests | Credits | Credits in all |
|---|---|---|---|---|---|---|---|
| Claude Code | 2.1.340 (Claude Code) | whole | 8 of 8 | 24.6 | 8 | 17,516.5 | 171,533 |
| Aider | aider 0.86.2 | whole | 8 of 8 | 10.0 | 2 | 989.5 | 8,798 |
| Continue | 1.5.47 | whole | 8 of 8 | 42.5 | 10 | 7,444 | 51,919 |
| Cline | 3.0.76 | whole | 8 of 8 | 79.8 | 7.5 | 8,194 | 70,954 |
| Codex | codex-cli 0.174.0 | whole | 8 of 8 | 13.6 | 9.5 | 11,477.5 | 91,934 |

| Task | Claude Code | Aider | Continue | Cline | Codex |
|---|---|---|---|---|---|
| `cart-total` | pass | pass | pass | pass | pass |
| `discount-boundary` | pass | pass | pass | pass | pass |
| `free-slots` | pass | pass | pass | pass | pass |
| `median-report` | pass | pass | pass | pass | pass |
| `parse-duration` | pass | pass | pass | pass | pass |
| `slug` | pass | pass | pass | pass | pass |
| `split-row` | pass | pass | pass | pass | pass |
| `stock-threshold` | pass | pass | pass | pass | pass |

### `groq-small`: GPT-OSS 20B (Groq) (`openai/gpt-oss-20b`, a window of 131,072 tokens)

Run on 2026-12-08 (UTC), on Darwin arm64, with 300 s for each task. Aider waited 60 s between two tasks. Noted: M1 Pro, 16 GB, Ollama 0.40.

| Agent | Version | Recipe | Passed | Seconds | Requests | Credits | Credits in all |
|---|---|---|---|---|---|---|---|
| Aider | aider 0.86.2 | whole | 7 of 8 | 5.0 | 2 | 875.5 | 7,888 |

| Task | Aider |
|---|---|
| `cart-total` | pass |
| `discount-boundary` | pass |
| `free-slots` | pass |
| `median-report` | pass |
| `parse-duration` | pass |
| `slug` | pass |
| `split-row` | fail |
| `stock-threshold` | pass |

### `standard`: Qwen 3.5 4B (`qwen3.5:4b-q4_K_M`, a window of 8,192 tokens)

Run on 2026-12-08 (UTC), on Darwin arm64, with 300 s for each task. Noted: M1 Pro, 16 GB, Ollama 0.40.

| Agent | Version | Recipe | Passed | Seconds | Requests | Credits | Credits in all |
|---|---|---|---|---|---|---|---|
| Claude Code | 2.1.339 (Claude Code) | small | 5 of 8 | 102.0 | 9 | 4,757 | 44,072 |
| Aider | aider 0.86.2 | small | 7 of 8 | 19.5 | 2 | 913.5 | 7,427 |
| Continue | 1.5.47 | small | 6 of 8 | 40.2 | 6 | 2,516.5 | 24,166 |
| Cline | 3.0.76 | small | 4 of 8 | 100.9 | 14 | 7,605.5 | 51,172 |
| Codex | codex-cli 0.174.0 | small | 7 of 8 | 44.1 | 10 | 3,374 | 41,374 |

| Task | Claude Code | Aider | Continue | Cline | Codex |
|---|---|---|---|---|---|
| `cart-total` | pass | pass | pass | pass | pass |
| `discount-boundary` | pass | pass | pass | fail | pass |
| `free-slots` | fail | pass | pass | pass | pass |
| `median-report` | pass | pass | pass | pass | pass |
| `parse-duration` | fail | fail | fail | fail | fail |
| `slug` | pass | pass | fail | fail | pass |
| `split-row` | fail | pass | pass | pass | pass |
| `stock-threshold` | pass | pass | pass | fail | pass |
