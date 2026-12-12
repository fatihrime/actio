## Results

Written by the eval's runner from its files in `evals/retrieval/results/`, a section for each model that embeds. Every question is searched among the passages of all the knowledge base's documents together, both languages', three ways, each cut to the six passages a model is shown: `both`, the product's search, its rankings by vectors and by words fused; `vectors`, its rankings by vectors alone, fused; `words`, its rankings by words alone, fused. A passage is right when it is under the question's section, in either language. A question's rank is the place of the first right passage; recall@k is the share of questions ranked k or better, and MRR the mean of 1 / rank, 0 for a question with none.

### `bge-m3`, on `ollama`

Its vectors were recorded on 2026-12-12, on Apple M1 Pro, 16 GB, Ollama 0.40.16. The knowledge base: `en`, 5 documents of 122 passages; `tr`, 5 documents of 123 passages. 60 questions, each asked in every language: 36 clear, 10 exact, 14 follow-up.

| Language | Kind | Way | Questions | Recall@1 | Recall@3 | Recall@6 | MRR |
|---|---|---|---|---|---|---|---|
| `en` | all | `both` | 60 | 0.667 | 0.867 | 0.917 | 0.762 |
| `en` | all | `vectors` | 60 | 0.900 | 0.950 | 0.983 | 0.928 |
| `en` | all | `words` | 60 | 0.367 | 0.500 | 0.683 | 0.463 |
| `en` | clear | `both` | 36 | 0.694 | 0.917 | 0.944 | 0.797 |
| `en` | clear | `vectors` | 36 | 0.917 | 0.972 | 0.972 | 0.940 |
| `en` | clear | `words` | 36 | 0.361 | 0.556 | 0.750 | 0.487 |
| `en` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.933 |
| `en` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `en` | exact | `words` | 10 | 0.800 | 0.800 | 0.900 | 0.825 |
| `en` | follow-up | `both` | 14 | 0.429 | 0.643 | 0.786 | 0.548 |
| `en` | follow-up | `vectors` | 14 | 0.786 | 0.857 | 1.000 | 0.848 |
| `en` | follow-up | `words` | 14 | 0.071 | 0.143 | 0.357 | 0.142 |
| `tr` | all | `both` | 60 | 0.700 | 0.933 | 0.983 | 0.813 |
| `tr` | all | `vectors` | 60 | 0.917 | 0.933 | 1.000 | 0.937 |
| `tr` | all | `words` | 60 | 0.433 | 0.600 | 0.650 | 0.512 |
| `tr` | clear | `both` | 36 | 0.722 | 0.944 | 1.000 | 0.831 |
| `tr` | clear | `vectors` | 36 | 0.944 | 0.972 | 1.000 | 0.959 |
| `tr` | clear | `words` | 36 | 0.389 | 0.639 | 0.667 | 0.496 |
| `tr` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.933 |
| `tr` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `tr` | exact | `words` | 10 | 0.800 | 0.900 | 1.000 | 0.867 |
| `tr` | follow-up | `both` | 14 | 0.500 | 0.857 | 0.929 | 0.681 |
| `tr` | follow-up | `vectors` | 14 | 0.786 | 0.786 | 1.000 | 0.833 |
| `tr` | follow-up | `words` | 14 | 0.286 | 0.286 | 0.357 | 0.298 |
