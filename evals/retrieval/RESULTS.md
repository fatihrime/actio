## Results

Written by the eval's runner from its files in `evals/retrieval/results/`, a section for each run: the models file's model that embeds first, then the runs compared, of `evals/retrieval/compared.toml`, by their names. Every question is searched among the passages of all the knowledge base's documents together, both languages', three ways, each cut to the six passages a model is shown: `both`, the product's search, its rankings by vectors and by words fused; `vectors`, its rankings by vectors alone, fused; `words`, its rankings by words alone, fused. A passage is right when it is under the question's section, in either language. A question's rank is the place of the first right passage; recall@k is the share of questions ranked k or better, and MRR the mean of 1 / rank, 0 for a question with none.

### Side by side

One row for each run and language, over all kinds of question: recall@1, recall@6 and MRR by `vectors`, the rankings by vectors alone, then by `both`, the product's search. The models file's model that embeds comes first, then the runs compared, by their names.

| Run | Model | Length | Language | Recall@1, `vectors` | Recall@6, `vectors` | MRR, `vectors` | Recall@1, `both` | Recall@6, `both` | MRR, `both` |
|---|---|---|---|---|---|---|---|---|---|
| `bge-m3` | `bge-m3` | 1,024 | `en` | 0.900 | 0.983 | 0.928 | 0.667 | 0.917 | 0.762 |
| `bge-m3` | `bge-m3` | 1,024 | `tr` | 0.917 | 1.000 | 0.937 | 0.700 | 0.983 | 0.813 |
| `embeddinggemma-2-270m-bf16` | `embeddinggemma-2:270m-bf16-text` | 768 | `en` | 0.850 | 0.983 | 0.907 | 0.667 | 1.000 | 0.801 |
| `embeddinggemma-2-270m-bf16` | `embeddinggemma-2:270m-bf16-text` | 768 | `tr` | 0.867 | 0.950 | 0.895 | 0.683 | 0.933 | 0.786 |
| `embeddinggemma-2-270m-bf16-prefixed` | `embeddinggemma-2:270m-bf16-text` | 768 | `en` | 0.867 | 0.967 | 0.903 | 0.650 | 0.967 | 0.773 |
| `embeddinggemma-2-270m-bf16-prefixed` | `embeddinggemma-2:270m-bf16-text` | 768 | `tr` | 0.917 | 0.950 | 0.929 | 0.633 | 0.933 | 0.758 |
| `embeddinggemma-2-270m-nvfp4` | `embeddinggemma-2:270m` | 768 | `en` | 0.833 | 0.983 | 0.896 | 0.633 | 1.000 | 0.777 |
| `embeddinggemma-2-270m-nvfp4` | `embeddinggemma-2:270m` | 768 | `tr` | 0.767 | 0.900 | 0.826 | 0.650 | 0.883 | 0.751 |
| `embeddinggemma-2-270m-nvfp4-prefixed` | `embeddinggemma-2:270m` | 768 | `en` | 0.867 | 0.983 | 0.915 | 0.700 | 0.983 | 0.801 |
| `embeddinggemma-2-270m-nvfp4-prefixed` | `embeddinggemma-2:270m` | 768 | `tr` | 0.883 | 0.950 | 0.912 | 0.617 | 0.917 | 0.743 |
| `embeddinggemma-300m` | `embeddinggemma` | 768 | `en` | 0.917 | 0.983 | 0.947 | 0.717 | 0.967 | 0.797 |
| `embeddinggemma-300m` | `embeddinggemma` | 768 | `tr` | 0.850 | 0.950 | 0.893 | 0.667 | 0.983 | 0.783 |
| `embeddinggemma-300m-prefixed` | `embeddinggemma` | 768 | `en` | 0.900 | 0.983 | 0.938 | 0.667 | 0.983 | 0.775 |
| `embeddinggemma-300m-prefixed` | `embeddinggemma` | 768 | `tr` | 0.933 | 0.983 | 0.949 | 0.700 | 0.983 | 0.797 |
| `nomic-embed-text-v2-moe` | `nomic-embed-text-v2-moe` | 768 | `en` | 0.833 | 0.967 | 0.892 | 0.650 | 0.967 | 0.759 |
| `nomic-embed-text-v2-moe` | `nomic-embed-text-v2-moe` | 768 | `tr` | 0.867 | 0.967 | 0.901 | 0.750 | 0.950 | 0.829 |
| `nomic-embed-text-v2-moe-prefixed` | `nomic-embed-text-v2-moe` | 768 | `en` | 0.833 | 0.950 | 0.885 | 0.650 | 0.933 | 0.752 |
| `nomic-embed-text-v2-moe-prefixed` | `nomic-embed-text-v2-moe` | 768 | `tr` | 0.867 | 0.950 | 0.896 | 0.733 | 0.933 | 0.809 |
| `qwen3-embedding-0.6b` | `qwen3-embedding:0.6b` | 1,024 | `en` | 0.767 | 0.933 | 0.827 | 0.733 | 0.917 | 0.792 |
| `qwen3-embedding-0.6b` | `qwen3-embedding:0.6b` | 1,024 | `tr` | 0.717 | 0.933 | 0.806 | 0.700 | 0.950 | 0.804 |
| `qwen3-embedding-0.6b-prefixed` | `qwen3-embedding:0.6b` | 1,024 | `en` | 0.867 | 0.983 | 0.919 | 0.717 | 0.983 | 0.814 |
| `qwen3-embedding-0.6b-prefixed` | `qwen3-embedding:0.6b` | 1,024 | `tr` | 0.733 | 0.950 | 0.827 | 0.650 | 0.950 | 0.773 |
| `snowflake-arctic-embed2` | `snowflake-arctic-embed2` | 1,024 | `en` | 0.900 | 1.000 | 0.938 | 0.683 | 1.000 | 0.793 |
| `snowflake-arctic-embed2` | `snowflake-arctic-embed2` | 1,024 | `tr` | 0.883 | 0.983 | 0.928 | 0.750 | 0.967 | 0.838 |
| `snowflake-arctic-embed2-prefixed` | `snowflake-arctic-embed2` | 1,024 | `en` | 0.917 | 1.000 | 0.950 | 0.717 | 1.000 | 0.817 |
| `snowflake-arctic-embed2-prefixed` | `snowflake-arctic-embed2` | 1,024 | `tr` | 0.900 | 1.000 | 0.939 | 0.733 | 0.950 | 0.826 |

### `bge-m3`, on `ollama`

Its vectors, of 1,024 numbers, were recorded on 2026-12-12, on Apple M1 Pro, 16 GB, Ollama 0.40.16. The model was sent nothing before a question or a passage. The knowledge base: `en`, 5 documents of 122 passages; `tr`, 5 documents of 123 passages. 60 questions, each asked in every language: 36 clear, 10 exact, 14 follow-up.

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

### `embeddinggemma-2-270m-bf16`: `embeddinggemma-2:270m-bf16-text`, on `ollama`

The run `embeddinggemma-2-270m-bf16` of `evals/retrieval/compared.toml`. Its vectors, of 768 numbers, padded with zeros to the 1,024 a passage keeps, were recorded on 2026-12-12, on Apple M1 Pro, 16 GB, Ollama 0.40.16. The model was sent nothing before a question or a passage. The knowledge base: `en`, 5 documents of 122 passages; `tr`, 5 documents of 123 passages. 60 questions, each asked in every language: 36 clear, 10 exact, 14 follow-up.

| Language | Kind | Way | Questions | Recall@1 | Recall@3 | Recall@6 | MRR |
|---|---|---|---|---|---|---|---|
| `en` | all | `both` | 60 | 0.667 | 0.917 | 1.000 | 0.801 |
| `en` | all | `vectors` | 60 | 0.850 | 0.950 | 0.983 | 0.907 |
| `en` | all | `words` | 60 | 0.367 | 0.500 | 0.683 | 0.463 |
| `en` | clear | `both` | 36 | 0.750 | 0.944 | 1.000 | 0.857 |
| `en` | clear | `vectors` | 36 | 0.889 | 0.972 | 0.972 | 0.931 |
| `en` | clear | `words` | 36 | 0.361 | 0.556 | 0.750 | 0.487 |
| `en` | exact | `both` | 10 | 0.900 | 0.900 | 1.000 | 0.925 |
| `en` | exact | `vectors` | 10 | 0.900 | 1.000 | 1.000 | 0.950 |
| `en` | exact | `words` | 10 | 0.800 | 0.800 | 0.900 | 0.825 |
| `en` | follow-up | `both` | 14 | 0.286 | 0.857 | 1.000 | 0.571 |
| `en` | follow-up | `vectors` | 14 | 0.714 | 0.857 | 1.000 | 0.816 |
| `en` | follow-up | `words` | 14 | 0.071 | 0.143 | 0.357 | 0.142 |
| `tr` | all | `both` | 60 | 0.683 | 0.883 | 0.933 | 0.786 |
| `tr` | all | `vectors` | 60 | 0.867 | 0.900 | 0.950 | 0.895 |
| `tr` | all | `words` | 60 | 0.433 | 0.600 | 0.650 | 0.512 |
| `tr` | clear | `both` | 36 | 0.694 | 0.889 | 0.944 | 0.794 |
| `tr` | clear | `vectors` | 36 | 0.833 | 0.889 | 0.944 | 0.874 |
| `tr` | clear | `words` | 36 | 0.389 | 0.639 | 0.667 | 0.496 |
| `tr` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.933 |
| `tr` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `tr` | exact | `words` | 10 | 0.800 | 0.900 | 1.000 | 0.867 |
| `tr` | follow-up | `both` | 14 | 0.500 | 0.786 | 0.857 | 0.661 |
| `tr` | follow-up | `vectors` | 14 | 0.857 | 0.857 | 0.929 | 0.875 |
| `tr` | follow-up | `words` | 14 | 0.286 | 0.286 | 0.357 | 0.298 |

### `embeddinggemma-2-270m-bf16-prefixed`: `embeddinggemma-2:270m-bf16-text`, on `ollama`

The run `embeddinggemma-2-270m-bf16-prefixed` of `evals/retrieval/compared.toml`. Its vectors, of 768 numbers, padded with zeros to the 1,024 a passage keeps, were recorded on 2026-12-12, on Apple M1 Pro, 16 GB, Ollama 0.40.16. The model was sent `"task: search result | query: "` before a question, and `"title: none | text: "` before a passage. The knowledge base: `en`, 5 documents of 122 passages; `tr`, 5 documents of 123 passages. 60 questions, each asked in every language: 36 clear, 10 exact, 14 follow-up.

| Language | Kind | Way | Questions | Recall@1 | Recall@3 | Recall@6 | MRR |
|---|---|---|---|---|---|---|---|
| `en` | all | `both` | 60 | 0.650 | 0.900 | 0.967 | 0.773 |
| `en` | all | `vectors` | 60 | 0.867 | 0.933 | 0.967 | 0.903 |
| `en` | all | `words` | 60 | 0.367 | 0.500 | 0.683 | 0.463 |
| `en` | clear | `both` | 36 | 0.694 | 0.944 | 0.972 | 0.817 |
| `en` | clear | `vectors` | 36 | 0.917 | 0.972 | 0.972 | 0.940 |
| `en` | clear | `words` | 36 | 0.361 | 0.556 | 0.750 | 0.487 |
| `en` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.933 |
| `en` | exact | `vectors` | 10 | 0.900 | 1.000 | 1.000 | 0.933 |
| `en` | exact | `words` | 10 | 0.800 | 0.800 | 0.900 | 0.825 |
| `en` | follow-up | `both` | 14 | 0.357 | 0.714 | 0.929 | 0.546 |
| `en` | follow-up | `vectors` | 14 | 0.714 | 0.786 | 0.929 | 0.786 |
| `en` | follow-up | `words` | 14 | 0.071 | 0.143 | 0.357 | 0.142 |
| `tr` | all | `both` | 60 | 0.633 | 0.883 | 0.933 | 0.758 |
| `tr` | all | `vectors` | 60 | 0.917 | 0.933 | 0.950 | 0.929 |
| `tr` | all | `words` | 60 | 0.433 | 0.600 | 0.650 | 0.512 |
| `tr` | clear | `both` | 36 | 0.611 | 0.917 | 0.944 | 0.755 |
| `tr` | clear | `vectors` | 36 | 0.889 | 0.917 | 0.944 | 0.910 |
| `tr` | clear | `words` | 36 | 0.389 | 0.639 | 0.667 | 0.496 |
| `tr` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.933 |
| `tr` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `tr` | exact | `words` | 10 | 0.800 | 0.900 | 1.000 | 0.867 |
| `tr` | follow-up | `both` | 14 | 0.500 | 0.714 | 0.857 | 0.643 |
| `tr` | follow-up | `vectors` | 14 | 0.929 | 0.929 | 0.929 | 0.929 |
| `tr` | follow-up | `words` | 14 | 0.286 | 0.286 | 0.357 | 0.298 |

### `embeddinggemma-2-270m-nvfp4`: `embeddinggemma-2:270m`, on `ollama`

The run `embeddinggemma-2-270m-nvfp4` of `evals/retrieval/compared.toml`. Its vectors, of 768 numbers, padded with zeros to the 1,024 a passage keeps, were recorded on 2026-12-12, on Apple M1 Pro, 16 GB, Ollama 0.40.16. The model was sent nothing before a question or a passage. The knowledge base: `en`, 5 documents of 122 passages; `tr`, 5 documents of 123 passages. 60 questions, each asked in every language: 36 clear, 10 exact, 14 follow-up.

| Language | Kind | Way | Questions | Recall@1 | Recall@3 | Recall@6 | MRR |
|---|---|---|---|---|---|---|---|
| `en` | all | `both` | 60 | 0.633 | 0.900 | 1.000 | 0.777 |
| `en` | all | `vectors` | 60 | 0.833 | 0.950 | 0.983 | 0.896 |
| `en` | all | `words` | 60 | 0.367 | 0.500 | 0.683 | 0.463 |
| `en` | clear | `both` | 36 | 0.694 | 0.944 | 1.000 | 0.829 |
| `en` | clear | `vectors` | 36 | 0.889 | 0.972 | 0.972 | 0.931 |
| `en` | clear | `words` | 36 | 0.361 | 0.556 | 0.750 | 0.487 |
| `en` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.933 |
| `en` | exact | `vectors` | 10 | 0.900 | 1.000 | 1.000 | 0.950 |
| `en` | exact | `words` | 10 | 0.800 | 0.800 | 0.900 | 0.825 |
| `en` | follow-up | `both` | 14 | 0.286 | 0.714 | 1.000 | 0.532 |
| `en` | follow-up | `vectors` | 14 | 0.643 | 0.857 | 1.000 | 0.768 |
| `en` | follow-up | `words` | 14 | 0.071 | 0.143 | 0.357 | 0.142 |
| `tr` | all | `both` | 60 | 0.650 | 0.867 | 0.883 | 0.751 |
| `tr` | all | `vectors` | 60 | 0.767 | 0.883 | 0.900 | 0.826 |
| `tr` | all | `words` | 60 | 0.433 | 0.600 | 0.650 | 0.512 |
| `tr` | clear | `both` | 36 | 0.611 | 0.889 | 0.917 | 0.746 |
| `tr` | clear | `vectors` | 36 | 0.833 | 0.917 | 0.917 | 0.875 |
| `tr` | clear | `words` | 36 | 0.389 | 0.639 | 0.667 | 0.496 |
| `tr` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.933 |
| `tr` | exact | `vectors` | 10 | 0.900 | 1.000 | 1.000 | 0.950 |
| `tr` | exact | `words` | 10 | 0.800 | 0.900 | 1.000 | 0.867 |
| `tr` | follow-up | `both` | 14 | 0.571 | 0.714 | 0.714 | 0.631 |
| `tr` | follow-up | `vectors` | 14 | 0.500 | 0.714 | 0.786 | 0.610 |
| `tr` | follow-up | `words` | 14 | 0.286 | 0.286 | 0.357 | 0.298 |

### `embeddinggemma-2-270m-nvfp4-prefixed`: `embeddinggemma-2:270m`, on `ollama`

The run `embeddinggemma-2-270m-nvfp4-prefixed` of `evals/retrieval/compared.toml`. Its vectors, of 768 numbers, padded with zeros to the 1,024 a passage keeps, were recorded on 2026-12-12, on Apple M1 Pro, 16 GB, Ollama 0.40.16. The model was sent `"task: search result | query: "` before a question, and `"title: none | text: "` before a passage. The knowledge base: `en`, 5 documents of 122 passages; `tr`, 5 documents of 123 passages. 60 questions, each asked in every language: 36 clear, 10 exact, 14 follow-up.

| Language | Kind | Way | Questions | Recall@1 | Recall@3 | Recall@6 | MRR |
|---|---|---|---|---|---|---|---|
| `en` | all | `both` | 60 | 0.700 | 0.900 | 0.983 | 0.801 |
| `en` | all | `vectors` | 60 | 0.867 | 0.950 | 0.983 | 0.915 |
| `en` | all | `words` | 60 | 0.367 | 0.500 | 0.683 | 0.463 |
| `en` | clear | `both` | 36 | 0.778 | 0.917 | 0.972 | 0.857 |
| `en` | clear | `vectors` | 36 | 0.917 | 0.972 | 0.972 | 0.944 |
| `en` | clear | `words` | 36 | 0.361 | 0.556 | 0.750 | 0.487 |
| `en` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.933 |
| `en` | exact | `vectors` | 10 | 0.900 | 1.000 | 1.000 | 0.950 |
| `en` | exact | `words` | 10 | 0.800 | 0.800 | 0.900 | 0.825 |
| `en` | follow-up | `both` | 14 | 0.357 | 0.786 | 1.000 | 0.564 |
| `en` | follow-up | `vectors` | 14 | 0.714 | 0.857 | 1.000 | 0.814 |
| `en` | follow-up | `words` | 14 | 0.071 | 0.143 | 0.357 | 0.142 |
| `tr` | all | `both` | 60 | 0.617 | 0.900 | 0.917 | 0.743 |
| `tr` | all | `vectors` | 60 | 0.883 | 0.933 | 0.950 | 0.912 |
| `tr` | all | `words` | 60 | 0.433 | 0.600 | 0.650 | 0.512 |
| `tr` | clear | `both` | 36 | 0.639 | 0.917 | 0.917 | 0.755 |
| `tr` | clear | `vectors` | 36 | 0.917 | 0.917 | 0.944 | 0.924 |
| `tr` | clear | `words` | 36 | 0.389 | 0.639 | 0.667 | 0.496 |
| `tr` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.933 |
| `tr` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `tr` | exact | `words` | 10 | 0.800 | 0.900 | 1.000 | 0.867 |
| `tr` | follow-up | `both` | 14 | 0.357 | 0.786 | 0.857 | 0.577 |
| `tr` | follow-up | `vectors` | 14 | 0.714 | 0.929 | 0.929 | 0.821 |
| `tr` | follow-up | `words` | 14 | 0.286 | 0.286 | 0.357 | 0.298 |

### `embeddinggemma-300m`: `embeddinggemma`, on `ollama`

The run `embeddinggemma-300m` of `evals/retrieval/compared.toml`. Its vectors, of 768 numbers, padded with zeros to the 1,024 a passage keeps, were recorded on 2026-12-12, on Apple M1 Pro, 16 GB, Ollama 0.40.16. The model was sent nothing before a question or a passage. The knowledge base: `en`, 5 documents of 122 passages; `tr`, 5 documents of 123 passages. 60 questions, each asked in every language: 36 clear, 10 exact, 14 follow-up.

| Language | Kind | Way | Questions | Recall@1 | Recall@3 | Recall@6 | MRR |
|---|---|---|---|---|---|---|---|
| `en` | all | `both` | 60 | 0.717 | 0.850 | 0.967 | 0.797 |
| `en` | all | `vectors` | 60 | 0.917 | 0.983 | 0.983 | 0.947 |
| `en` | all | `words` | 60 | 0.367 | 0.500 | 0.683 | 0.463 |
| `en` | clear | `both` | 36 | 0.778 | 0.889 | 1.000 | 0.855 |
| `en` | clear | `vectors` | 36 | 0.972 | 0.972 | 0.972 | 0.972 |
| `en` | clear | `words` | 36 | 0.361 | 0.556 | 0.750 | 0.487 |
| `en` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.933 |
| `en` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `en` | exact | `words` | 10 | 0.800 | 0.800 | 0.900 | 0.825 |
| `en` | follow-up | `both` | 14 | 0.429 | 0.643 | 0.857 | 0.550 |
| `en` | follow-up | `vectors` | 14 | 0.714 | 1.000 | 1.000 | 0.845 |
| `en` | follow-up | `words` | 14 | 0.071 | 0.143 | 0.357 | 0.142 |
| `tr` | all | `both` | 60 | 0.667 | 0.883 | 0.983 | 0.783 |
| `tr` | all | `vectors` | 60 | 0.850 | 0.933 | 0.950 | 0.893 |
| `tr` | all | `words` | 60 | 0.433 | 0.600 | 0.650 | 0.512 |
| `tr` | clear | `both` | 36 | 0.694 | 0.889 | 0.972 | 0.799 |
| `tr` | clear | `vectors` | 36 | 0.889 | 0.972 | 0.972 | 0.931 |
| `tr` | clear | `words` | 36 | 0.389 | 0.639 | 0.667 | 0.496 |
| `tr` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.950 |
| `tr` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `tr` | exact | `words` | 10 | 0.800 | 0.900 | 1.000 | 0.867 |
| `tr` | follow-up | `both` | 14 | 0.429 | 0.786 | 1.000 | 0.625 |
| `tr` | follow-up | `vectors` | 14 | 0.643 | 0.786 | 0.857 | 0.720 |
| `tr` | follow-up | `words` | 14 | 0.286 | 0.286 | 0.357 | 0.298 |

### `embeddinggemma-300m-prefixed`: `embeddinggemma`, on `ollama`

The run `embeddinggemma-300m-prefixed` of `evals/retrieval/compared.toml`. Its vectors, of 768 numbers, padded with zeros to the 1,024 a passage keeps, were recorded on 2026-12-12, on Apple M1 Pro, 16 GB, Ollama 0.40.16. The model was sent `"task: search result | query: "` before a question, and `"title: none | text: "` before a passage. The knowledge base: `en`, 5 documents of 122 passages; `tr`, 5 documents of 123 passages. 60 questions, each asked in every language: 36 clear, 10 exact, 14 follow-up.

| Language | Kind | Way | Questions | Recall@1 | Recall@3 | Recall@6 | MRR |
|---|---|---|---|---|---|---|---|
| `en` | all | `both` | 60 | 0.667 | 0.850 | 0.983 | 0.775 |
| `en` | all | `vectors` | 60 | 0.900 | 0.967 | 0.983 | 0.938 |
| `en` | all | `words` | 60 | 0.367 | 0.500 | 0.683 | 0.463 |
| `en` | clear | `both` | 36 | 0.722 | 0.944 | 1.000 | 0.829 |
| `en` | clear | `vectors` | 36 | 0.944 | 0.972 | 0.972 | 0.958 |
| `en` | clear | `words` | 36 | 0.361 | 0.556 | 0.750 | 0.487 |
| `en` | exact | `both` | 10 | 0.900 | 0.900 | 1.000 | 0.925 |
| `en` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `en` | exact | `words` | 10 | 0.800 | 0.800 | 0.900 | 0.825 |
| `en` | follow-up | `both` | 14 | 0.357 | 0.571 | 0.929 | 0.529 |
| `en` | follow-up | `vectors` | 14 | 0.714 | 0.929 | 1.000 | 0.839 |
| `en` | follow-up | `words` | 14 | 0.071 | 0.143 | 0.357 | 0.142 |
| `tr` | all | `both` | 60 | 0.700 | 0.883 | 0.983 | 0.797 |
| `tr` | all | `vectors` | 60 | 0.933 | 0.950 | 0.983 | 0.949 |
| `tr` | all | `words` | 60 | 0.433 | 0.600 | 0.650 | 0.512 |
| `tr` | clear | `both` | 36 | 0.722 | 0.889 | 1.000 | 0.811 |
| `tr` | clear | `vectors` | 36 | 0.917 | 0.944 | 0.972 | 0.938 |
| `tr` | clear | `words` | 36 | 0.389 | 0.639 | 0.667 | 0.496 |
| `tr` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.950 |
| `tr` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `tr` | exact | `words` | 10 | 0.800 | 0.900 | 1.000 | 0.867 |
| `tr` | follow-up | `both` | 14 | 0.500 | 0.786 | 0.929 | 0.651 |
| `tr` | follow-up | `vectors` | 14 | 0.929 | 0.929 | 1.000 | 0.941 |
| `tr` | follow-up | `words` | 14 | 0.286 | 0.286 | 0.357 | 0.298 |

### `nomic-embed-text-v2-moe`: `nomic-embed-text-v2-moe`, on `ollama`

The run `nomic-embed-text-v2-moe` of `evals/retrieval/compared.toml`. Its vectors, of 768 numbers, padded with zeros to the 1,024 a passage keeps, were recorded on 2026-12-12, on Apple M1 Pro, 16 GB, Ollama 0.40.16. The model was sent nothing before a question or a passage. The knowledge base: `en`, 5 documents of 122 passages; `tr`, 5 documents of 123 passages. 60 questions, each asked in every language: 36 clear, 10 exact, 14 follow-up.

| Language | Kind | Way | Questions | Recall@1 | Recall@3 | Recall@6 | MRR |
|---|---|---|---|---|---|---|---|
| `en` | all | `both` | 60 | 0.650 | 0.817 | 0.967 | 0.759 |
| `en` | all | `vectors` | 60 | 0.833 | 0.950 | 0.967 | 0.892 |
| `en` | all | `words` | 60 | 0.367 | 0.500 | 0.683 | 0.463 |
| `en` | clear | `both` | 36 | 0.694 | 0.889 | 0.972 | 0.806 |
| `en` | clear | `vectors` | 36 | 0.833 | 0.944 | 0.972 | 0.894 |
| `en` | clear | `words` | 36 | 0.361 | 0.556 | 0.750 | 0.487 |
| `en` | exact | `both` | 10 | 0.900 | 0.900 | 1.000 | 0.925 |
| `en` | exact | `vectors` | 10 | 0.900 | 1.000 | 1.000 | 0.933 |
| `en` | exact | `words` | 10 | 0.800 | 0.800 | 0.900 | 0.825 |
| `en` | follow-up | `both` | 14 | 0.357 | 0.571 | 0.929 | 0.517 |
| `en` | follow-up | `vectors` | 14 | 0.786 | 0.929 | 0.929 | 0.857 |
| `en` | follow-up | `words` | 14 | 0.071 | 0.143 | 0.357 | 0.142 |
| `tr` | all | `both` | 60 | 0.750 | 0.917 | 0.950 | 0.829 |
| `tr` | all | `vectors` | 60 | 0.867 | 0.933 | 0.967 | 0.901 |
| `tr` | all | `words` | 60 | 0.433 | 0.600 | 0.650 | 0.512 |
| `tr` | clear | `both` | 36 | 0.750 | 0.917 | 0.972 | 0.836 |
| `tr` | clear | `vectors` | 36 | 0.861 | 0.944 | 0.972 | 0.904 |
| `tr` | clear | `words` | 36 | 0.389 | 0.639 | 0.667 | 0.496 |
| `tr` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.950 |
| `tr` | exact | `vectors` | 10 | 0.900 | 1.000 | 1.000 | 0.933 |
| `tr` | exact | `words` | 10 | 0.800 | 0.900 | 1.000 | 0.867 |
| `tr` | follow-up | `both` | 14 | 0.643 | 0.857 | 0.857 | 0.726 |
| `tr` | follow-up | `vectors` | 14 | 0.857 | 0.857 | 0.929 | 0.869 |
| `tr` | follow-up | `words` | 14 | 0.286 | 0.286 | 0.357 | 0.298 |

### `nomic-embed-text-v2-moe-prefixed`: `nomic-embed-text-v2-moe`, on `ollama`

The run `nomic-embed-text-v2-moe-prefixed` of `evals/retrieval/compared.toml`. Its vectors, of 768 numbers, padded with zeros to the 1,024 a passage keeps, were recorded on 2026-12-12, on Apple M1 Pro, 16 GB, Ollama 0.40.16. The model was sent `"search_query: "` before a question, and `"search_document: "` before a passage. The knowledge base: `en`, 5 documents of 122 passages; `tr`, 5 documents of 123 passages. 60 questions, each asked in every language: 36 clear, 10 exact, 14 follow-up.

| Language | Kind | Way | Questions | Recall@1 | Recall@3 | Recall@6 | MRR |
|---|---|---|---|---|---|---|---|
| `en` | all | `both` | 60 | 0.650 | 0.817 | 0.933 | 0.752 |
| `en` | all | `vectors` | 60 | 0.833 | 0.933 | 0.950 | 0.885 |
| `en` | all | `words` | 60 | 0.367 | 0.500 | 0.683 | 0.463 |
| `en` | clear | `both` | 36 | 0.694 | 0.889 | 0.972 | 0.804 |
| `en` | clear | `vectors` | 36 | 0.833 | 0.944 | 0.944 | 0.889 |
| `en` | clear | `words` | 36 | 0.361 | 0.556 | 0.750 | 0.487 |
| `en` | exact | `both` | 10 | 0.900 | 0.900 | 1.000 | 0.925 |
| `en` | exact | `vectors` | 10 | 0.900 | 0.900 | 1.000 | 0.925 |
| `en` | exact | `words` | 10 | 0.800 | 0.800 | 0.900 | 0.825 |
| `en` | follow-up | `both` | 14 | 0.357 | 0.571 | 0.786 | 0.496 |
| `en` | follow-up | `vectors` | 14 | 0.786 | 0.929 | 0.929 | 0.845 |
| `en` | follow-up | `words` | 14 | 0.071 | 0.143 | 0.357 | 0.142 |
| `tr` | all | `both` | 60 | 0.733 | 0.883 | 0.933 | 0.809 |
| `tr` | all | `vectors` | 60 | 0.867 | 0.917 | 0.950 | 0.896 |
| `tr` | all | `words` | 60 | 0.433 | 0.600 | 0.650 | 0.512 |
| `tr` | clear | `both` | 36 | 0.750 | 0.861 | 0.944 | 0.820 |
| `tr` | clear | `vectors` | 36 | 0.861 | 0.917 | 0.972 | 0.896 |
| `tr` | clear | `words` | 36 | 0.389 | 0.639 | 0.667 | 0.496 |
| `tr` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.933 |
| `tr` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `tr` | exact | `words` | 10 | 0.800 | 0.900 | 1.000 | 0.867 |
| `tr` | follow-up | `both` | 14 | 0.571 | 0.857 | 0.857 | 0.691 |
| `tr` | follow-up | `vectors` | 14 | 0.786 | 0.857 | 0.857 | 0.821 |
| `tr` | follow-up | `words` | 14 | 0.286 | 0.286 | 0.357 | 0.298 |

### `qwen3-embedding-0.6b`: `qwen3-embedding:0.6b`, on `ollama`

The run `qwen3-embedding-0.6b` of `evals/retrieval/compared.toml`. Its vectors, of 1,024 numbers, were recorded on 2026-12-12, on Apple M1 Pro, 16 GB, Ollama 0.40.16. The model was sent nothing before a question or a passage. The knowledge base: `en`, 5 documents of 122 passages; `tr`, 5 documents of 123 passages. 60 questions, each asked in every language: 36 clear, 10 exact, 14 follow-up.

| Language | Kind | Way | Questions | Recall@1 | Recall@3 | Recall@6 | MRR |
|---|---|---|---|---|---|---|---|
| `en` | all | `both` | 60 | 0.733 | 0.833 | 0.917 | 0.792 |
| `en` | all | `vectors` | 60 | 0.767 | 0.883 | 0.933 | 0.827 |
| `en` | all | `words` | 60 | 0.367 | 0.500 | 0.683 | 0.463 |
| `en` | clear | `both` | 36 | 0.806 | 0.944 | 0.972 | 0.873 |
| `en` | clear | `vectors` | 36 | 0.861 | 0.944 | 0.972 | 0.905 |
| `en` | clear | `words` | 36 | 0.361 | 0.556 | 0.750 | 0.487 |
| `en` | exact | `both` | 10 | 0.900 | 0.900 | 0.900 | 0.900 |
| `en` | exact | `vectors` | 10 | 0.900 | 0.900 | 1.000 | 0.920 |
| `en` | exact | `words` | 10 | 0.800 | 0.800 | 0.900 | 0.825 |
| `en` | follow-up | `both` | 14 | 0.429 | 0.500 | 0.786 | 0.506 |
| `en` | follow-up | `vectors` | 14 | 0.429 | 0.714 | 0.786 | 0.559 |
| `en` | follow-up | `words` | 14 | 0.071 | 0.143 | 0.357 | 0.142 |
| `tr` | all | `both` | 60 | 0.700 | 0.917 | 0.950 | 0.804 |
| `tr` | all | `vectors` | 60 | 0.717 | 0.900 | 0.933 | 0.806 |
| `tr` | all | `words` | 60 | 0.433 | 0.600 | 0.650 | 0.512 |
| `tr` | clear | `both` | 36 | 0.667 | 0.917 | 0.944 | 0.782 |
| `tr` | clear | `vectors` | 36 | 0.778 | 0.944 | 0.944 | 0.847 |
| `tr` | clear | `words` | 36 | 0.389 | 0.639 | 0.667 | 0.496 |
| `tr` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.950 |
| `tr` | exact | `vectors` | 10 | 0.800 | 0.900 | 1.000 | 0.875 |
| `tr` | exact | `words` | 10 | 0.800 | 0.900 | 1.000 | 0.867 |
| `tr` | follow-up | `both` | 14 | 0.643 | 0.857 | 0.929 | 0.756 |
| `tr` | follow-up | `vectors` | 14 | 0.500 | 0.786 | 0.857 | 0.649 |
| `tr` | follow-up | `words` | 14 | 0.286 | 0.286 | 0.357 | 0.298 |

### `qwen3-embedding-0.6b-prefixed`: `qwen3-embedding:0.6b`, on `ollama`

The run `qwen3-embedding-0.6b-prefixed` of `evals/retrieval/compared.toml`. Its vectors, of 1,024 numbers, were recorded on 2026-12-12, on Apple M1 Pro, 16 GB, Ollama 0.40.16. The model was sent `"Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery:"` before a question, and nothing before a passage. The knowledge base: `en`, 5 documents of 122 passages; `tr`, 5 documents of 123 passages. 60 questions, each asked in every language: 36 clear, 10 exact, 14 follow-up.

| Language | Kind | Way | Questions | Recall@1 | Recall@3 | Recall@6 | MRR |
|---|---|---|---|---|---|---|---|
| `en` | all | `both` | 60 | 0.717 | 0.917 | 0.983 | 0.814 |
| `en` | all | `vectors` | 60 | 0.867 | 0.983 | 0.983 | 0.919 |
| `en` | all | `words` | 60 | 0.367 | 0.500 | 0.683 | 0.463 |
| `en` | clear | `both` | 36 | 0.778 | 0.944 | 1.000 | 0.854 |
| `en` | clear | `vectors` | 36 | 0.833 | 0.972 | 0.972 | 0.898 |
| `en` | clear | `words` | 36 | 0.361 | 0.556 | 0.750 | 0.487 |
| `en` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.933 |
| `en` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `en` | exact | `words` | 10 | 0.800 | 0.800 | 0.900 | 0.825 |
| `en` | follow-up | `both` | 14 | 0.429 | 0.786 | 0.929 | 0.625 |
| `en` | follow-up | `vectors` | 14 | 0.857 | 1.000 | 1.000 | 0.917 |
| `en` | follow-up | `words` | 14 | 0.071 | 0.143 | 0.357 | 0.142 |
| `tr` | all | `both` | 60 | 0.650 | 0.917 | 0.950 | 0.773 |
| `tr` | all | `vectors` | 60 | 0.733 | 0.917 | 0.950 | 0.827 |
| `tr` | all | `words` | 60 | 0.433 | 0.600 | 0.650 | 0.512 |
| `tr` | clear | `both` | 36 | 0.611 | 0.889 | 0.944 | 0.746 |
| `tr` | clear | `vectors` | 36 | 0.750 | 0.944 | 0.944 | 0.843 |
| `tr` | clear | `words` | 36 | 0.389 | 0.639 | 0.667 | 0.496 |
| `tr` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.933 |
| `tr` | exact | `vectors` | 10 | 0.900 | 0.900 | 1.000 | 0.920 |
| `tr` | exact | `words` | 10 | 0.800 | 0.900 | 1.000 | 0.867 |
| `tr` | follow-up | `both` | 14 | 0.571 | 0.929 | 0.929 | 0.726 |
| `tr` | follow-up | `vectors` | 14 | 0.571 | 0.857 | 0.929 | 0.720 |
| `tr` | follow-up | `words` | 14 | 0.286 | 0.286 | 0.357 | 0.298 |

### `snowflake-arctic-embed2`: `snowflake-arctic-embed2`, on `ollama`

The run `snowflake-arctic-embed2` of `evals/retrieval/compared.toml`. Its vectors, of 1,024 numbers, were recorded on 2026-12-12, on Apple M1 Pro, 16 GB, Ollama 0.40.16. The model was sent nothing before a question or a passage. The knowledge base: `en`, 5 documents of 122 passages; `tr`, 5 documents of 123 passages. 60 questions, each asked in every language: 36 clear, 10 exact, 14 follow-up.

| Language | Kind | Way | Questions | Recall@1 | Recall@3 | Recall@6 | MRR |
|---|---|---|---|---|---|---|---|
| `en` | all | `both` | 60 | 0.683 | 0.883 | 1.000 | 0.793 |
| `en` | all | `vectors` | 60 | 0.900 | 0.983 | 1.000 | 0.938 |
| `en` | all | `words` | 60 | 0.367 | 0.500 | 0.683 | 0.463 |
| `en` | clear | `both` | 36 | 0.750 | 0.944 | 1.000 | 0.850 |
| `en` | clear | `vectors` | 36 | 0.917 | 0.972 | 1.000 | 0.947 |
| `en` | clear | `words` | 36 | 0.361 | 0.556 | 0.750 | 0.487 |
| `en` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.933 |
| `en` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `en` | exact | `words` | 10 | 0.800 | 0.800 | 0.900 | 0.825 |
| `en` | follow-up | `both` | 14 | 0.357 | 0.643 | 1.000 | 0.549 |
| `en` | follow-up | `vectors` | 14 | 0.786 | 1.000 | 1.000 | 0.869 |
| `en` | follow-up | `words` | 14 | 0.071 | 0.143 | 0.357 | 0.142 |
| `tr` | all | `both` | 60 | 0.750 | 0.933 | 0.967 | 0.838 |
| `tr` | all | `vectors` | 60 | 0.883 | 0.967 | 0.983 | 0.928 |
| `tr` | all | `words` | 60 | 0.433 | 0.600 | 0.650 | 0.512 |
| `tr` | clear | `both` | 36 | 0.750 | 0.944 | 1.000 | 0.851 |
| `tr` | clear | `vectors` | 36 | 0.889 | 1.000 | 1.000 | 0.944 |
| `tr` | clear | `words` | 36 | 0.389 | 0.639 | 0.667 | 0.496 |
| `tr` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.933 |
| `tr` | exact | `vectors` | 10 | 0.900 | 1.000 | 1.000 | 0.950 |
| `tr` | exact | `words` | 10 | 0.800 | 0.900 | 1.000 | 0.867 |
| `tr` | follow-up | `both` | 14 | 0.643 | 0.857 | 0.857 | 0.738 |
| `tr` | follow-up | `vectors` | 14 | 0.857 | 0.857 | 0.929 | 0.869 |
| `tr` | follow-up | `words` | 14 | 0.286 | 0.286 | 0.357 | 0.298 |

### `snowflake-arctic-embed2-prefixed`: `snowflake-arctic-embed2`, on `ollama`

The run `snowflake-arctic-embed2-prefixed` of `evals/retrieval/compared.toml`. Its vectors, of 1,024 numbers, were recorded on 2026-12-12, on Apple M1 Pro, 16 GB, Ollama 0.40.16. The model was sent `"query: "` before a question, and nothing before a passage. The knowledge base: `en`, 5 documents of 122 passages; `tr`, 5 documents of 123 passages. 60 questions, each asked in every language: 36 clear, 10 exact, 14 follow-up.

| Language | Kind | Way | Questions | Recall@1 | Recall@3 | Recall@6 | MRR |
|---|---|---|---|---|---|---|---|
| `en` | all | `both` | 60 | 0.717 | 0.883 | 1.000 | 0.817 |
| `en` | all | `vectors` | 60 | 0.917 | 0.967 | 1.000 | 0.950 |
| `en` | all | `words` | 60 | 0.367 | 0.500 | 0.683 | 0.463 |
| `en` | clear | `both` | 36 | 0.778 | 0.944 | 1.000 | 0.859 |
| `en` | clear | `vectors` | 36 | 0.917 | 0.972 | 1.000 | 0.951 |
| `en` | clear | `words` | 36 | 0.361 | 0.556 | 0.750 | 0.487 |
| `en` | exact | `both` | 10 | 0.900 | 0.900 | 1.000 | 0.925 |
| `en` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `en` | exact | `words` | 10 | 0.800 | 0.800 | 0.900 | 0.825 |
| `en` | follow-up | `both` | 14 | 0.429 | 0.714 | 1.000 | 0.633 |
| `en` | follow-up | `vectors` | 14 | 0.857 | 0.929 | 1.000 | 0.911 |
| `en` | follow-up | `words` | 14 | 0.071 | 0.143 | 0.357 | 0.142 |
| `tr` | all | `both` | 60 | 0.733 | 0.933 | 0.950 | 0.826 |
| `tr` | all | `vectors` | 60 | 0.900 | 0.967 | 1.000 | 0.939 |
| `tr` | all | `words` | 60 | 0.433 | 0.600 | 0.650 | 0.512 |
| `tr` | clear | `both` | 36 | 0.750 | 0.944 | 0.972 | 0.839 |
| `tr` | clear | `vectors` | 36 | 0.917 | 1.000 | 1.000 | 0.958 |
| `tr` | clear | `words` | 36 | 0.389 | 0.639 | 0.667 | 0.496 |
| `tr` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.933 |
| `tr` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `tr` | exact | `words` | 10 | 0.800 | 0.900 | 1.000 | 0.867 |
| `tr` | follow-up | `both` | 14 | 0.571 | 0.857 | 0.857 | 0.714 |
| `tr` | follow-up | `vectors` | 14 | 0.786 | 0.857 | 1.000 | 0.845 |
| `tr` | follow-up | `words` | 14 | 0.286 | 0.286 | 0.357 | 0.298 |
