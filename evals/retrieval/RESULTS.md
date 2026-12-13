## Results

Written by the eval's runner from its files in `evals/retrieval/results/`, a section for each run: the models file's model that embeds first, then the runs compared, of `evals/retrieval/compared.toml`, by their names. Every question is searched among the passages of all the knowledge base's documents together, both languages', three ways, each cut to the six passages a model is shown: `both`, the product's search, its rankings by vectors and by words fused; `vectors`, its rankings by vectors alone, fused; `words`, its rankings by words alone, fused. A passage is right when it is under the question's section, in either language. A question's rank is the place of the first right passage; recall@k is the share of questions ranked k or better, and MRR the mean of 1 / rank, 0 for a question with none.

### Side by side

One row for each run and language, over all kinds of question: recall@1, recall@6 and MRR by `vectors`, the rankings by vectors alone, then by `both`, the product's search. The models file's model that embeds comes first, then the runs compared, by their names.

| Run | Model | Length | Language | Recall@1, `vectors` | Recall@6, `vectors` | MRR, `vectors` | Recall@1, `both` | Recall@6, `both` | MRR, `both` |
|---|---|---|---|---|---|---|---|---|---|
| `bge-m3` | `bge-m3` | 1,024 | `en` | 0.900 | 0.983 | 0.928 | 0.917 | 0.983 | 0.944 |
| `bge-m3` | `bge-m3` | 1,024 | `tr` | 0.900 | 1.000 | 0.930 | 0.883 | 1.000 | 0.929 |
| `embeddinggemma-2-270m-bf16` | `embeddinggemma-2:270m-bf16-text` | 768 | `en` | 0.850 | 0.983 | 0.905 | 0.900 | 0.983 | 0.931 |
| `embeddinggemma-2-270m-bf16` | `embeddinggemma-2:270m-bf16-text` | 768 | `tr` | 0.867 | 0.967 | 0.898 | 0.800 | 0.967 | 0.867 |
| `embeddinggemma-2-270m-bf16-prefixed` | `embeddinggemma-2:270m-bf16-text` | 768 | `en` | 0.867 | 0.983 | 0.908 | 0.867 | 0.983 | 0.915 |
| `embeddinggemma-2-270m-bf16-prefixed` | `embeddinggemma-2:270m-bf16-text` | 768 | `tr` | 0.900 | 0.950 | 0.921 | 0.833 | 0.967 | 0.892 |
| `embeddinggemma-2-270m-nvfp4` | `embeddinggemma-2:270m` | 768 | `en` | 0.850 | 0.983 | 0.905 | 0.867 | 0.983 | 0.917 |
| `embeddinggemma-2-270m-nvfp4` | `embeddinggemma-2:270m` | 768 | `tr` | 0.767 | 0.900 | 0.826 | 0.800 | 0.933 | 0.854 |
| `embeddinggemma-2-270m-nvfp4-prefixed` | `embeddinggemma-2:270m` | 768 | `en` | 0.867 | 0.983 | 0.916 | 0.883 | 0.983 | 0.931 |
| `embeddinggemma-2-270m-nvfp4-prefixed` | `embeddinggemma-2:270m` | 768 | `tr` | 0.883 | 0.950 | 0.912 | 0.817 | 0.967 | 0.883 |
| `embeddinggemma-300m` | `embeddinggemma` | 768 | `en` | 0.917 | 0.983 | 0.950 | 0.933 | 0.983 | 0.956 |
| `embeddinggemma-300m` | `embeddinggemma` | 768 | `tr` | 0.850 | 0.950 | 0.893 | 0.883 | 0.983 | 0.920 |
| `embeddinggemma-300m-prefixed` | `embeddinggemma` | 768 | `en` | 0.917 | 0.983 | 0.942 | 0.900 | 0.983 | 0.931 |
| `embeddinggemma-300m-prefixed` | `embeddinggemma` | 768 | `tr` | 0.933 | 0.983 | 0.949 | 0.917 | 1.000 | 0.948 |
| `nomic-embed-text-v2-moe` | `nomic-embed-text-v2-moe` | 768 | `en` | 0.833 | 0.983 | 0.896 | 0.883 | 0.967 | 0.920 |
| `nomic-embed-text-v2-moe` | `nomic-embed-text-v2-moe` | 768 | `tr` | 0.850 | 0.967 | 0.892 | 0.833 | 0.950 | 0.885 |
| `nomic-embed-text-v2-moe-prefixed` | `nomic-embed-text-v2-moe` | 768 | `en` | 0.850 | 0.950 | 0.896 | 0.900 | 0.983 | 0.928 |
| `nomic-embed-text-v2-moe-prefixed` | `nomic-embed-text-v2-moe` | 768 | `tr` | 0.867 | 0.950 | 0.896 | 0.850 | 0.950 | 0.886 |
| `qwen3-embedding-0.6b` | `qwen3-embedding:0.6b` | 1,024 | `en` | 0.767 | 0.967 | 0.839 | 0.800 | 0.967 | 0.859 |
| `qwen3-embedding-0.6b` | `qwen3-embedding:0.6b` | 1,024 | `tr` | 0.717 | 0.933 | 0.803 | 0.800 | 0.950 | 0.863 |
| `qwen3-embedding-0.6b-prefixed` | `qwen3-embedding:0.6b` | 1,024 | `en` | 0.883 | 0.983 | 0.928 | 0.900 | 0.983 | 0.942 |
| `qwen3-embedding-0.6b-prefixed` | `qwen3-embedding:0.6b` | 1,024 | `tr` | 0.733 | 0.950 | 0.827 | 0.767 | 0.967 | 0.851 |
| `snowflake-arctic-embed2` | `snowflake-arctic-embed2` | 1,024 | `en` | 0.900 | 1.000 | 0.938 | 0.917 | 1.000 | 0.954 |
| `snowflake-arctic-embed2` | `snowflake-arctic-embed2` | 1,024 | `tr` | 0.883 | 0.983 | 0.928 | 0.900 | 0.967 | 0.933 |
| `snowflake-arctic-embed2-prefixed` | `snowflake-arctic-embed2` | 1,024 | `en` | 0.933 | 1.000 | 0.963 | 0.933 | 1.000 | 0.964 |
| `snowflake-arctic-embed2-prefixed` | `snowflake-arctic-embed2` | 1,024 | `tr` | 0.900 | 1.000 | 0.939 | 0.867 | 0.983 | 0.920 |

### `bge-m3`, on `ollama`

Its vectors, of 1,024 numbers, were recorded on 2026-12-12, on Apple M1 Pro, 16 GB, Ollama 0.40.16. The model was sent nothing before a question or a passage. The knowledge base: `en`, 5 documents of 122 passages; `tr`, 5 documents of 123 passages. 60 questions, each asked in every language: 36 clear, 10 exact, 14 follow-up.

| Language | Kind | Way | Questions | Recall@1 | Recall@3 | Recall@6 | MRR |
|---|---|---|---|---|---|---|---|
| `en` | all | `both` | 60 | 0.917 | 0.967 | 0.983 | 0.944 |
| `en` | all | `vectors` | 60 | 0.900 | 0.950 | 0.983 | 0.928 |
| `en` | all | `words` | 60 | 0.367 | 0.500 | 0.683 | 0.463 |
| `en` | clear | `both` | 36 | 0.944 | 0.972 | 0.972 | 0.958 |
| `en` | clear | `vectors` | 36 | 0.917 | 0.972 | 0.972 | 0.940 |
| `en` | clear | `words` | 36 | 0.361 | 0.556 | 0.750 | 0.487 |
| `en` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.950 |
| `en` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `en` | exact | `words` | 10 | 0.800 | 0.800 | 0.900 | 0.825 |
| `en` | follow-up | `both` | 14 | 0.857 | 0.929 | 1.000 | 0.905 |
| `en` | follow-up | `vectors` | 14 | 0.786 | 0.857 | 1.000 | 0.848 |
| `en` | follow-up | `words` | 14 | 0.071 | 0.143 | 0.357 | 0.142 |
| `tr` | all | `both` | 60 | 0.883 | 0.967 | 1.000 | 0.929 |
| `tr` | all | `vectors` | 60 | 0.900 | 0.950 | 1.000 | 0.930 |
| `tr` | all | `words` | 60 | 0.433 | 0.600 | 0.650 | 0.513 |
| `tr` | clear | `both` | 36 | 0.917 | 1.000 | 1.000 | 0.954 |
| `tr` | clear | `vectors` | 36 | 0.944 | 0.972 | 1.000 | 0.959 |
| `tr` | clear | `words` | 36 | 0.389 | 0.639 | 0.667 | 0.496 |
| `tr` | exact | `both` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `tr` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `tr` | exact | `words` | 10 | 0.800 | 0.900 | 1.000 | 0.867 |
| `tr` | follow-up | `both` | 14 | 0.714 | 0.857 | 1.000 | 0.814 |
| `tr` | follow-up | `vectors` | 14 | 0.714 | 0.857 | 1.000 | 0.806 |
| `tr` | follow-up | `words` | 14 | 0.286 | 0.286 | 0.357 | 0.304 |

### `embeddinggemma-2-270m-bf16`: `embeddinggemma-2:270m-bf16-text`, on `ollama`

The run `embeddinggemma-2-270m-bf16` of `evals/retrieval/compared.toml`. Its vectors, of 768 numbers, padded with zeros to the 1,024 a passage keeps, were recorded on 2026-12-12, on Apple M1 Pro, 16 GB, Ollama 0.40.16. The model was sent nothing before a question or a passage. The knowledge base: `en`, 5 documents of 122 passages; `tr`, 5 documents of 123 passages. 60 questions, each asked in every language: 36 clear, 10 exact, 14 follow-up.

| Language | Kind | Way | Questions | Recall@1 | Recall@3 | Recall@6 | MRR |
|---|---|---|---|---|---|---|---|
| `en` | all | `both` | 60 | 0.900 | 0.950 | 0.983 | 0.931 |
| `en` | all | `vectors` | 60 | 0.850 | 0.950 | 0.983 | 0.905 |
| `en` | all | `words` | 60 | 0.367 | 0.500 | 0.683 | 0.463 |
| `en` | clear | `both` | 36 | 0.917 | 0.972 | 0.972 | 0.940 |
| `en` | clear | `vectors` | 36 | 0.889 | 0.972 | 0.972 | 0.931 |
| `en` | clear | `words` | 36 | 0.361 | 0.556 | 0.750 | 0.487 |
| `en` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.950 |
| `en` | exact | `vectors` | 10 | 0.900 | 1.000 | 1.000 | 0.950 |
| `en` | exact | `words` | 10 | 0.800 | 0.800 | 0.900 | 0.825 |
| `en` | follow-up | `both` | 14 | 0.857 | 0.857 | 1.000 | 0.893 |
| `en` | follow-up | `vectors` | 14 | 0.714 | 0.857 | 1.000 | 0.806 |
| `en` | follow-up | `words` | 14 | 0.071 | 0.143 | 0.357 | 0.142 |
| `tr` | all | `both` | 60 | 0.800 | 0.917 | 0.967 | 0.867 |
| `tr` | all | `vectors` | 60 | 0.867 | 0.900 | 0.967 | 0.898 |
| `tr` | all | `words` | 60 | 0.433 | 0.600 | 0.650 | 0.513 |
| `tr` | clear | `both` | 36 | 0.778 | 0.889 | 0.944 | 0.847 |
| `tr` | clear | `vectors` | 36 | 0.833 | 0.889 | 0.944 | 0.874 |
| `tr` | clear | `words` | 36 | 0.389 | 0.639 | 0.667 | 0.496 |
| `tr` | exact | `both` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `tr` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `tr` | exact | `words` | 10 | 0.800 | 0.900 | 1.000 | 0.867 |
| `tr` | follow-up | `both` | 14 | 0.714 | 0.929 | 1.000 | 0.821 |
| `tr` | follow-up | `vectors` | 14 | 0.857 | 0.857 | 1.000 | 0.887 |
| `tr` | follow-up | `words` | 14 | 0.286 | 0.286 | 0.357 | 0.304 |

### `embeddinggemma-2-270m-bf16-prefixed`: `embeddinggemma-2:270m-bf16-text`, on `ollama`

The run `embeddinggemma-2-270m-bf16-prefixed` of `evals/retrieval/compared.toml`. Its vectors, of 768 numbers, padded with zeros to the 1,024 a passage keeps, were recorded on 2026-12-12, on Apple M1 Pro, 16 GB, Ollama 0.40.16. The model was sent `"task: search result | query: "` before a question, and `"title: none | text: "` before a passage. The knowledge base: `en`, 5 documents of 122 passages; `tr`, 5 documents of 123 passages. 60 questions, each asked in every language: 36 clear, 10 exact, 14 follow-up.

| Language | Kind | Way | Questions | Recall@1 | Recall@3 | Recall@6 | MRR |
|---|---|---|---|---|---|---|---|
| `en` | all | `both` | 60 | 0.867 | 0.967 | 0.983 | 0.915 |
| `en` | all | `vectors` | 60 | 0.867 | 0.967 | 0.983 | 0.908 |
| `en` | all | `words` | 60 | 0.367 | 0.500 | 0.683 | 0.463 |
| `en` | clear | `both` | 36 | 0.917 | 0.972 | 0.972 | 0.944 |
| `en` | clear | `vectors` | 36 | 0.917 | 0.972 | 0.972 | 0.940 |
| `en` | clear | `words` | 36 | 0.361 | 0.556 | 0.750 | 0.487 |
| `en` | exact | `both` | 10 | 0.800 | 1.000 | 1.000 | 0.883 |
| `en` | exact | `vectors` | 10 | 0.900 | 1.000 | 1.000 | 0.933 |
| `en` | exact | `words` | 10 | 0.800 | 0.800 | 0.900 | 0.825 |
| `en` | follow-up | `both` | 14 | 0.786 | 0.929 | 1.000 | 0.863 |
| `en` | follow-up | `vectors` | 14 | 0.714 | 0.929 | 1.000 | 0.809 |
| `en` | follow-up | `words` | 14 | 0.071 | 0.143 | 0.357 | 0.142 |
| `tr` | all | `both` | 60 | 0.833 | 0.950 | 0.967 | 0.892 |
| `tr` | all | `vectors` | 60 | 0.900 | 0.933 | 0.950 | 0.921 |
| `tr` | all | `words` | 60 | 0.433 | 0.600 | 0.650 | 0.513 |
| `tr` | clear | `both` | 36 | 0.778 | 0.944 | 0.944 | 0.857 |
| `tr` | clear | `vectors` | 36 | 0.889 | 0.917 | 0.944 | 0.910 |
| `tr` | clear | `words` | 36 | 0.389 | 0.639 | 0.667 | 0.496 |
| `tr` | exact | `both` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `tr` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `tr` | exact | `words` | 10 | 0.800 | 0.900 | 1.000 | 0.867 |
| `tr` | follow-up | `both` | 14 | 0.857 | 0.929 | 1.000 | 0.905 |
| `tr` | follow-up | `vectors` | 14 | 0.857 | 0.929 | 0.929 | 0.893 |
| `tr` | follow-up | `words` | 14 | 0.286 | 0.286 | 0.357 | 0.304 |

### `embeddinggemma-2-270m-nvfp4`: `embeddinggemma-2:270m`, on `ollama`

The run `embeddinggemma-2-270m-nvfp4` of `evals/retrieval/compared.toml`. Its vectors, of 768 numbers, padded with zeros to the 1,024 a passage keeps, were recorded on 2026-12-12, on Apple M1 Pro, 16 GB, Ollama 0.40.16. The model was sent nothing before a question or a passage. The knowledge base: `en`, 5 documents of 122 passages; `tr`, 5 documents of 123 passages. 60 questions, each asked in every language: 36 clear, 10 exact, 14 follow-up.

| Language | Kind | Way | Questions | Recall@1 | Recall@3 | Recall@6 | MRR |
|---|---|---|---|---|---|---|---|
| `en` | all | `both` | 60 | 0.867 | 0.950 | 0.983 | 0.917 |
| `en` | all | `vectors` | 60 | 0.850 | 0.950 | 0.983 | 0.905 |
| `en` | all | `words` | 60 | 0.367 | 0.500 | 0.683 | 0.463 |
| `en` | clear | `both` | 36 | 0.889 | 0.972 | 0.972 | 0.931 |
| `en` | clear | `vectors` | 36 | 0.889 | 0.972 | 0.972 | 0.931 |
| `en` | clear | `words` | 36 | 0.361 | 0.556 | 0.750 | 0.487 |
| `en` | exact | `both` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `en` | exact | `vectors` | 10 | 0.900 | 1.000 | 1.000 | 0.950 |
| `en` | exact | `words` | 10 | 0.800 | 0.800 | 0.900 | 0.825 |
| `en` | follow-up | `both` | 14 | 0.714 | 0.857 | 1.000 | 0.821 |
| `en` | follow-up | `vectors` | 14 | 0.714 | 0.857 | 1.000 | 0.806 |
| `en` | follow-up | `words` | 14 | 0.071 | 0.143 | 0.357 | 0.142 |
| `tr` | all | `both` | 60 | 0.800 | 0.900 | 0.933 | 0.854 |
| `tr` | all | `vectors` | 60 | 0.767 | 0.883 | 0.900 | 0.826 |
| `tr` | all | `words` | 60 | 0.433 | 0.600 | 0.650 | 0.513 |
| `tr` | clear | `both` | 36 | 0.833 | 0.917 | 0.944 | 0.882 |
| `tr` | clear | `vectors` | 36 | 0.833 | 0.917 | 0.917 | 0.875 |
| `tr` | clear | `words` | 36 | 0.389 | 0.639 | 0.667 | 0.496 |
| `tr` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.950 |
| `tr` | exact | `vectors` | 10 | 0.900 | 1.000 | 1.000 | 0.950 |
| `tr` | exact | `words` | 10 | 0.800 | 0.900 | 1.000 | 0.867 |
| `tr` | follow-up | `both` | 14 | 0.643 | 0.786 | 0.857 | 0.714 |
| `tr` | follow-up | `vectors` | 14 | 0.500 | 0.714 | 0.786 | 0.610 |
| `tr` | follow-up | `words` | 14 | 0.286 | 0.286 | 0.357 | 0.304 |

### `embeddinggemma-2-270m-nvfp4-prefixed`: `embeddinggemma-2:270m`, on `ollama`

The run `embeddinggemma-2-270m-nvfp4-prefixed` of `evals/retrieval/compared.toml`. Its vectors, of 768 numbers, padded with zeros to the 1,024 a passage keeps, were recorded on 2026-12-12, on Apple M1 Pro, 16 GB, Ollama 0.40.16. The model was sent `"task: search result | query: "` before a question, and `"title: none | text: "` before a passage. The knowledge base: `en`, 5 documents of 122 passages; `tr`, 5 documents of 123 passages. 60 questions, each asked in every language: 36 clear, 10 exact, 14 follow-up.

| Language | Kind | Way | Questions | Recall@1 | Recall@3 | Recall@6 | MRR |
|---|---|---|---|---|---|---|---|
| `en` | all | `both` | 60 | 0.883 | 0.983 | 0.983 | 0.931 |
| `en` | all | `vectors` | 60 | 0.867 | 0.950 | 0.983 | 0.916 |
| `en` | all | `words` | 60 | 0.367 | 0.500 | 0.683 | 0.463 |
| `en` | clear | `both` | 36 | 0.944 | 0.972 | 0.972 | 0.958 |
| `en` | clear | `vectors` | 36 | 0.917 | 0.972 | 0.972 | 0.944 |
| `en` | clear | `words` | 36 | 0.361 | 0.556 | 0.750 | 0.487 |
| `en` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.950 |
| `en` | exact | `vectors` | 10 | 0.900 | 1.000 | 1.000 | 0.950 |
| `en` | exact | `words` | 10 | 0.800 | 0.800 | 0.900 | 0.825 |
| `en` | follow-up | `both` | 14 | 0.714 | 1.000 | 1.000 | 0.845 |
| `en` | follow-up | `vectors` | 14 | 0.714 | 0.857 | 1.000 | 0.818 |
| `en` | follow-up | `words` | 14 | 0.071 | 0.143 | 0.357 | 0.142 |
| `tr` | all | `both` | 60 | 0.817 | 0.950 | 0.967 | 0.883 |
| `tr` | all | `vectors` | 60 | 0.883 | 0.933 | 0.950 | 0.912 |
| `tr` | all | `words` | 60 | 0.433 | 0.600 | 0.650 | 0.513 |
| `tr` | clear | `both` | 36 | 0.806 | 0.944 | 0.944 | 0.870 |
| `tr` | clear | `vectors` | 36 | 0.917 | 0.917 | 0.944 | 0.924 |
| `tr` | clear | `words` | 36 | 0.389 | 0.639 | 0.667 | 0.496 |
| `tr` | exact | `both` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `tr` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `tr` | exact | `words` | 10 | 0.800 | 0.900 | 1.000 | 0.867 |
| `tr` | follow-up | `both` | 14 | 0.714 | 0.929 | 1.000 | 0.833 |
| `tr` | follow-up | `vectors` | 14 | 0.714 | 0.929 | 0.929 | 0.821 |
| `tr` | follow-up | `words` | 14 | 0.286 | 0.286 | 0.357 | 0.304 |

### `embeddinggemma-300m`: `embeddinggemma`, on `ollama`

The run `embeddinggemma-300m` of `evals/retrieval/compared.toml`. Its vectors, of 768 numbers, padded with zeros to the 1,024 a passage keeps, were recorded on 2026-12-12, on Apple M1 Pro, 16 GB, Ollama 0.40.16. The model was sent nothing before a question or a passage. The knowledge base: `en`, 5 documents of 122 passages; `tr`, 5 documents of 123 passages. 60 questions, each asked in every language: 36 clear, 10 exact, 14 follow-up.

| Language | Kind | Way | Questions | Recall@1 | Recall@3 | Recall@6 | MRR |
|---|---|---|---|---|---|---|---|
| `en` | all | `both` | 60 | 0.933 | 0.983 | 0.983 | 0.956 |
| `en` | all | `vectors` | 60 | 0.917 | 0.983 | 0.983 | 0.950 |
| `en` | all | `words` | 60 | 0.367 | 0.500 | 0.683 | 0.463 |
| `en` | clear | `both` | 36 | 0.972 | 0.972 | 0.972 | 0.972 |
| `en` | clear | `vectors` | 36 | 0.972 | 0.972 | 0.972 | 0.972 |
| `en` | clear | `words` | 36 | 0.361 | 0.556 | 0.750 | 0.487 |
| `en` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.950 |
| `en` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `en` | exact | `words` | 10 | 0.800 | 0.800 | 0.900 | 0.825 |
| `en` | follow-up | `both` | 14 | 0.857 | 1.000 | 1.000 | 0.917 |
| `en` | follow-up | `vectors` | 14 | 0.714 | 1.000 | 1.000 | 0.857 |
| `en` | follow-up | `words` | 14 | 0.071 | 0.143 | 0.357 | 0.142 |
| `tr` | all | `both` | 60 | 0.883 | 0.950 | 0.983 | 0.920 |
| `tr` | all | `vectors` | 60 | 0.850 | 0.933 | 0.950 | 0.893 |
| `tr` | all | `words` | 60 | 0.433 | 0.600 | 0.650 | 0.513 |
| `tr` | clear | `both` | 36 | 0.917 | 0.972 | 0.972 | 0.944 |
| `tr` | clear | `vectors` | 36 | 0.889 | 0.972 | 0.972 | 0.931 |
| `tr` | clear | `words` | 36 | 0.389 | 0.639 | 0.667 | 0.496 |
| `tr` | exact | `both` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `tr` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `tr` | exact | `words` | 10 | 0.800 | 0.900 | 1.000 | 0.867 |
| `tr` | follow-up | `both` | 14 | 0.714 | 0.857 | 1.000 | 0.800 |
| `tr` | follow-up | `vectors` | 14 | 0.643 | 0.786 | 0.857 | 0.720 |
| `tr` | follow-up | `words` | 14 | 0.286 | 0.286 | 0.357 | 0.304 |

### `embeddinggemma-300m-prefixed`: `embeddinggemma`, on `ollama`

The run `embeddinggemma-300m-prefixed` of `evals/retrieval/compared.toml`. Its vectors, of 768 numbers, padded with zeros to the 1,024 a passage keeps, were recorded on 2026-12-12, on Apple M1 Pro, 16 GB, Ollama 0.40.16. The model was sent `"task: search result | query: "` before a question, and `"title: none | text: "` before a passage. The knowledge base: `en`, 5 documents of 122 passages; `tr`, 5 documents of 123 passages. 60 questions, each asked in every language: 36 clear, 10 exact, 14 follow-up.

| Language | Kind | Way | Questions | Recall@1 | Recall@3 | Recall@6 | MRR |
|---|---|---|---|---|---|---|---|
| `en` | all | `both` | 60 | 0.900 | 0.967 | 0.983 | 0.931 |
| `en` | all | `vectors` | 60 | 0.917 | 0.950 | 0.983 | 0.942 |
| `en` | all | `words` | 60 | 0.367 | 0.500 | 0.683 | 0.463 |
| `en` | clear | `both` | 36 | 0.944 | 0.972 | 0.972 | 0.958 |
| `en` | clear | `vectors` | 36 | 0.944 | 0.972 | 0.972 | 0.958 |
| `en` | clear | `words` | 36 | 0.361 | 0.556 | 0.750 | 0.487 |
| `en` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.933 |
| `en` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `en` | exact | `words` | 10 | 0.800 | 0.800 | 0.900 | 0.825 |
| `en` | follow-up | `both` | 14 | 0.786 | 0.929 | 1.000 | 0.860 |
| `en` | follow-up | `vectors` | 14 | 0.786 | 0.857 | 1.000 | 0.857 |
| `en` | follow-up | `words` | 14 | 0.071 | 0.143 | 0.357 | 0.142 |
| `tr` | all | `both` | 60 | 0.917 | 0.967 | 1.000 | 0.948 |
| `tr` | all | `vectors` | 60 | 0.933 | 0.950 | 0.983 | 0.949 |
| `tr` | all | `words` | 60 | 0.433 | 0.600 | 0.650 | 0.513 |
| `tr` | clear | `both` | 36 | 0.889 | 0.972 | 1.000 | 0.935 |
| `tr` | clear | `vectors` | 36 | 0.917 | 0.944 | 0.972 | 0.938 |
| `tr` | clear | `words` | 36 | 0.389 | 0.639 | 0.667 | 0.496 |
| `tr` | exact | `both` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `tr` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `tr` | exact | `words` | 10 | 0.800 | 0.900 | 1.000 | 0.867 |
| `tr` | follow-up | `both` | 14 | 0.929 | 0.929 | 1.000 | 0.943 |
| `tr` | follow-up | `vectors` | 14 | 0.929 | 0.929 | 1.000 | 0.943 |
| `tr` | follow-up | `words` | 14 | 0.286 | 0.286 | 0.357 | 0.304 |

### `nomic-embed-text-v2-moe`: `nomic-embed-text-v2-moe`, on `ollama`

The run `nomic-embed-text-v2-moe` of `evals/retrieval/compared.toml`. Its vectors, of 768 numbers, padded with zeros to the 1,024 a passage keeps, were recorded on 2026-12-12, on Apple M1 Pro, 16 GB, Ollama 0.40.16. The model was sent nothing before a question or a passage. The knowledge base: `en`, 5 documents of 122 passages; `tr`, 5 documents of 123 passages. 60 questions, each asked in every language: 36 clear, 10 exact, 14 follow-up.

| Language | Kind | Way | Questions | Recall@1 | Recall@3 | Recall@6 | MRR |
|---|---|---|---|---|---|---|---|
| `en` | all | `both` | 60 | 0.883 | 0.950 | 0.967 | 0.920 |
| `en` | all | `vectors` | 60 | 0.833 | 0.950 | 0.983 | 0.896 |
| `en` | all | `words` | 60 | 0.367 | 0.500 | 0.683 | 0.463 |
| `en` | clear | `both` | 36 | 0.917 | 0.944 | 0.972 | 0.936 |
| `en` | clear | `vectors` | 36 | 0.833 | 0.944 | 0.972 | 0.894 |
| `en` | clear | `words` | 36 | 0.361 | 0.556 | 0.750 | 0.487 |
| `en` | exact | `both` | 10 | 0.800 | 1.000 | 1.000 | 0.900 |
| `en` | exact | `vectors` | 10 | 0.900 | 1.000 | 1.000 | 0.933 |
| `en` | exact | `words` | 10 | 0.800 | 0.800 | 0.900 | 0.825 |
| `en` | follow-up | `both` | 14 | 0.857 | 0.929 | 0.929 | 0.893 |
| `en` | follow-up | `vectors` | 14 | 0.786 | 0.929 | 1.000 | 0.871 |
| `en` | follow-up | `words` | 14 | 0.071 | 0.143 | 0.357 | 0.142 |
| `tr` | all | `both` | 60 | 0.833 | 0.933 | 0.950 | 0.885 |
| `tr` | all | `vectors` | 60 | 0.850 | 0.933 | 0.967 | 0.892 |
| `tr` | all | `words` | 60 | 0.433 | 0.600 | 0.650 | 0.513 |
| `tr` | clear | `both` | 36 | 0.778 | 0.944 | 0.972 | 0.863 |
| `tr` | clear | `vectors` | 36 | 0.861 | 0.944 | 0.972 | 0.904 |
| `tr` | clear | `words` | 36 | 0.389 | 0.639 | 0.667 | 0.496 |
| `tr` | exact | `both` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `tr` | exact | `vectors` | 10 | 0.900 | 1.000 | 1.000 | 0.933 |
| `tr` | exact | `words` | 10 | 0.800 | 0.900 | 1.000 | 0.867 |
| `tr` | follow-up | `both` | 14 | 0.857 | 0.857 | 0.857 | 0.857 |
| `tr` | follow-up | `vectors` | 14 | 0.786 | 0.857 | 0.929 | 0.833 |
| `tr` | follow-up | `words` | 14 | 0.286 | 0.286 | 0.357 | 0.304 |

### `nomic-embed-text-v2-moe-prefixed`: `nomic-embed-text-v2-moe`, on `ollama`

The run `nomic-embed-text-v2-moe-prefixed` of `evals/retrieval/compared.toml`. Its vectors, of 768 numbers, padded with zeros to the 1,024 a passage keeps, were recorded on 2026-12-12, on Apple M1 Pro, 16 GB, Ollama 0.40.16. The model was sent `"search_query: "` before a question, and `"search_document: "` before a passage. The knowledge base: `en`, 5 documents of 122 passages; `tr`, 5 documents of 123 passages. 60 questions, each asked in every language: 36 clear, 10 exact, 14 follow-up.

| Language | Kind | Way | Questions | Recall@1 | Recall@3 | Recall@6 | MRR |
|---|---|---|---|---|---|---|---|
| `en` | all | `both` | 60 | 0.900 | 0.950 | 0.983 | 0.928 |
| `en` | all | `vectors` | 60 | 0.850 | 0.933 | 0.950 | 0.896 |
| `en` | all | `words` | 60 | 0.367 | 0.500 | 0.683 | 0.463 |
| `en` | clear | `both` | 36 | 0.917 | 0.944 | 0.972 | 0.935 |
| `en` | clear | `vectors` | 36 | 0.833 | 0.944 | 0.944 | 0.889 |
| `en` | clear | `words` | 36 | 0.361 | 0.556 | 0.750 | 0.487 |
| `en` | exact | `both` | 10 | 0.800 | 1.000 | 1.000 | 0.883 |
| `en` | exact | `vectors` | 10 | 0.900 | 0.900 | 1.000 | 0.925 |
| `en` | exact | `words` | 10 | 0.800 | 0.800 | 0.900 | 0.825 |
| `en` | follow-up | `both` | 14 | 0.929 | 0.929 | 1.000 | 0.941 |
| `en` | follow-up | `vectors` | 14 | 0.857 | 0.929 | 0.929 | 0.893 |
| `en` | follow-up | `words` | 14 | 0.071 | 0.143 | 0.357 | 0.142 |
| `tr` | all | `both` | 60 | 0.850 | 0.933 | 0.950 | 0.886 |
| `tr` | all | `vectors` | 60 | 0.867 | 0.917 | 0.950 | 0.896 |
| `tr` | all | `words` | 60 | 0.433 | 0.600 | 0.650 | 0.513 |
| `tr` | clear | `both` | 36 | 0.833 | 0.944 | 0.972 | 0.880 |
| `tr` | clear | `vectors` | 36 | 0.861 | 0.917 | 0.972 | 0.896 |
| `tr` | clear | `words` | 36 | 0.389 | 0.639 | 0.667 | 0.496 |
| `tr` | exact | `both` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `tr` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `tr` | exact | `words` | 10 | 0.800 | 0.900 | 1.000 | 0.867 |
| `tr` | follow-up | `both` | 14 | 0.786 | 0.857 | 0.857 | 0.821 |
| `tr` | follow-up | `vectors` | 14 | 0.786 | 0.857 | 0.857 | 0.821 |
| `tr` | follow-up | `words` | 14 | 0.286 | 0.286 | 0.357 | 0.304 |

### `qwen3-embedding-0.6b`: `qwen3-embedding:0.6b`, on `ollama`

The run `qwen3-embedding-0.6b` of `evals/retrieval/compared.toml`. Its vectors, of 1,024 numbers, were recorded on 2026-12-12, on Apple M1 Pro, 16 GB, Ollama 0.40.16. The model was sent nothing before a question or a passage. The knowledge base: `en`, 5 documents of 122 passages; `tr`, 5 documents of 123 passages. 60 questions, each asked in every language: 36 clear, 10 exact, 14 follow-up.

| Language | Kind | Way | Questions | Recall@1 | Recall@3 | Recall@6 | MRR |
|---|---|---|---|---|---|---|---|
| `en` | all | `both` | 60 | 0.800 | 0.917 | 0.967 | 0.859 |
| `en` | all | `vectors` | 60 | 0.767 | 0.883 | 0.967 | 0.839 |
| `en` | all | `words` | 60 | 0.367 | 0.500 | 0.683 | 0.463 |
| `en` | clear | `both` | 36 | 0.917 | 0.972 | 0.972 | 0.944 |
| `en` | clear | `vectors` | 36 | 0.861 | 0.944 | 0.972 | 0.905 |
| `en` | clear | `words` | 36 | 0.361 | 0.556 | 0.750 | 0.487 |
| `en` | exact | `both` | 10 | 0.900 | 0.900 | 1.000 | 0.920 |
| `en` | exact | `vectors` | 10 | 0.900 | 0.900 | 1.000 | 0.920 |
| `en` | exact | `words` | 10 | 0.800 | 0.800 | 0.900 | 0.825 |
| `en` | follow-up | `both` | 14 | 0.429 | 0.786 | 0.929 | 0.598 |
| `en` | follow-up | `vectors` | 14 | 0.429 | 0.714 | 0.929 | 0.610 |
| `en` | follow-up | `words` | 14 | 0.071 | 0.143 | 0.357 | 0.142 |
| `tr` | all | `both` | 60 | 0.800 | 0.933 | 0.950 | 0.863 |
| `tr` | all | `vectors` | 60 | 0.717 | 0.900 | 0.933 | 0.803 |
| `tr` | all | `words` | 60 | 0.433 | 0.600 | 0.650 | 0.513 |
| `tr` | clear | `both` | 36 | 0.778 | 0.944 | 0.944 | 0.857 |
| `tr` | clear | `vectors` | 36 | 0.778 | 0.944 | 0.944 | 0.847 |
| `tr` | clear | `words` | 36 | 0.389 | 0.639 | 0.667 | 0.496 |
| `tr` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.933 |
| `tr` | exact | `vectors` | 10 | 0.800 | 0.900 | 1.000 | 0.875 |
| `tr` | exact | `words` | 10 | 0.800 | 0.900 | 1.000 | 0.867 |
| `tr` | follow-up | `both` | 14 | 0.786 | 0.857 | 0.929 | 0.827 |
| `tr` | follow-up | `vectors` | 14 | 0.500 | 0.786 | 0.857 | 0.637 |
| `tr` | follow-up | `words` | 14 | 0.286 | 0.286 | 0.357 | 0.304 |

### `qwen3-embedding-0.6b-prefixed`: `qwen3-embedding:0.6b`, on `ollama`

The run `qwen3-embedding-0.6b-prefixed` of `evals/retrieval/compared.toml`. Its vectors, of 1,024 numbers, were recorded on 2026-12-12, on Apple M1 Pro, 16 GB, Ollama 0.40.16. The model was sent `"Instruct: Given a web search query, retrieve relevant passages that answer the query\nQuery:"` before a question, and nothing before a passage. The knowledge base: `en`, 5 documents of 122 passages; `tr`, 5 documents of 123 passages. 60 questions, each asked in every language: 36 clear, 10 exact, 14 follow-up.

| Language | Kind | Way | Questions | Recall@1 | Recall@3 | Recall@6 | MRR |
|---|---|---|---|---|---|---|---|
| `en` | all | `both` | 60 | 0.900 | 0.983 | 0.983 | 0.942 |
| `en` | all | `vectors` | 60 | 0.883 | 0.983 | 0.983 | 0.928 |
| `en` | all | `words` | 60 | 0.367 | 0.500 | 0.683 | 0.463 |
| `en` | clear | `both` | 36 | 0.917 | 0.972 | 0.972 | 0.944 |
| `en` | clear | `vectors` | 36 | 0.833 | 0.972 | 0.972 | 0.898 |
| `en` | clear | `words` | 36 | 0.361 | 0.556 | 0.750 | 0.487 |
| `en` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.950 |
| `en` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `en` | exact | `words` | 10 | 0.800 | 0.800 | 0.900 | 0.825 |
| `en` | follow-up | `both` | 14 | 0.857 | 1.000 | 1.000 | 0.929 |
| `en` | follow-up | `vectors` | 14 | 0.929 | 1.000 | 1.000 | 0.952 |
| `en` | follow-up | `words` | 14 | 0.071 | 0.143 | 0.357 | 0.142 |
| `tr` | all | `both` | 60 | 0.767 | 0.933 | 0.967 | 0.851 |
| `tr` | all | `vectors` | 60 | 0.733 | 0.917 | 0.950 | 0.827 |
| `tr` | all | `words` | 60 | 0.433 | 0.600 | 0.650 | 0.513 |
| `tr` | clear | `both` | 36 | 0.750 | 0.944 | 0.972 | 0.843 |
| `tr` | clear | `vectors` | 36 | 0.750 | 0.944 | 0.944 | 0.843 |
| `tr` | clear | `words` | 36 | 0.389 | 0.639 | 0.667 | 0.496 |
| `tr` | exact | `both` | 10 | 0.900 | 0.900 | 1.000 | 0.925 |
| `tr` | exact | `vectors` | 10 | 0.900 | 0.900 | 1.000 | 0.920 |
| `tr` | exact | `words` | 10 | 0.800 | 0.900 | 1.000 | 0.867 |
| `tr` | follow-up | `both` | 14 | 0.714 | 0.929 | 0.929 | 0.821 |
| `tr` | follow-up | `vectors` | 14 | 0.571 | 0.857 | 0.929 | 0.720 |
| `tr` | follow-up | `words` | 14 | 0.286 | 0.286 | 0.357 | 0.304 |

### `snowflake-arctic-embed2`: `snowflake-arctic-embed2`, on `ollama`

The run `snowflake-arctic-embed2` of `evals/retrieval/compared.toml`. Its vectors, of 1,024 numbers, were recorded on 2026-12-12, on Apple M1 Pro, 16 GB, Ollama 0.40.16. The model was sent nothing before a question or a passage. The knowledge base: `en`, 5 documents of 122 passages; `tr`, 5 documents of 123 passages. 60 questions, each asked in every language: 36 clear, 10 exact, 14 follow-up.

| Language | Kind | Way | Questions | Recall@1 | Recall@3 | Recall@6 | MRR |
|---|---|---|---|---|---|---|---|
| `en` | all | `both` | 60 | 0.917 | 0.983 | 1.000 | 0.954 |
| `en` | all | `vectors` | 60 | 0.900 | 0.983 | 1.000 | 0.938 |
| `en` | all | `words` | 60 | 0.367 | 0.500 | 0.683 | 0.463 |
| `en` | clear | `both` | 36 | 0.944 | 1.000 | 1.000 | 0.972 |
| `en` | clear | `vectors` | 36 | 0.917 | 0.972 | 1.000 | 0.947 |
| `en` | clear | `words` | 36 | 0.361 | 0.556 | 0.750 | 0.487 |
| `en` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.950 |
| `en` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `en` | exact | `words` | 10 | 0.800 | 0.800 | 0.900 | 0.825 |
| `en` | follow-up | `both` | 14 | 0.857 | 0.929 | 1.000 | 0.911 |
| `en` | follow-up | `vectors` | 14 | 0.786 | 1.000 | 1.000 | 0.869 |
| `en` | follow-up | `words` | 14 | 0.071 | 0.143 | 0.357 | 0.142 |
| `tr` | all | `both` | 60 | 0.900 | 0.967 | 0.967 | 0.933 |
| `tr` | all | `vectors` | 60 | 0.883 | 0.967 | 0.983 | 0.928 |
| `tr` | all | `words` | 60 | 0.433 | 0.600 | 0.650 | 0.513 |
| `tr` | clear | `both` | 36 | 0.917 | 1.000 | 1.000 | 0.958 |
| `tr` | clear | `vectors` | 36 | 0.889 | 1.000 | 1.000 | 0.944 |
| `tr` | clear | `words` | 36 | 0.389 | 0.639 | 0.667 | 0.496 |
| `tr` | exact | `both` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `tr` | exact | `vectors` | 10 | 0.900 | 1.000 | 1.000 | 0.950 |
| `tr` | exact | `words` | 10 | 0.800 | 0.900 | 1.000 | 0.867 |
| `tr` | follow-up | `both` | 14 | 0.786 | 0.857 | 0.857 | 0.821 |
| `tr` | follow-up | `vectors` | 14 | 0.857 | 0.857 | 0.929 | 0.869 |
| `tr` | follow-up | `words` | 14 | 0.286 | 0.286 | 0.357 | 0.304 |

### `snowflake-arctic-embed2-prefixed`: `snowflake-arctic-embed2`, on `ollama`

The run `snowflake-arctic-embed2-prefixed` of `evals/retrieval/compared.toml`. Its vectors, of 1,024 numbers, were recorded on 2026-12-12, on Apple M1 Pro, 16 GB, Ollama 0.40.16. The model was sent `"query: "` before a question, and nothing before a passage. The knowledge base: `en`, 5 documents of 122 passages; `tr`, 5 documents of 123 passages. 60 questions, each asked in every language: 36 clear, 10 exact, 14 follow-up.

| Language | Kind | Way | Questions | Recall@1 | Recall@3 | Recall@6 | MRR |
|---|---|---|---|---|---|---|---|
| `en` | all | `both` | 60 | 0.933 | 1.000 | 1.000 | 0.964 |
| `en` | all | `vectors` | 60 | 0.933 | 0.983 | 1.000 | 0.963 |
| `en` | all | `words` | 60 | 0.367 | 0.500 | 0.683 | 0.463 |
| `en` | clear | `both` | 36 | 0.944 | 1.000 | 1.000 | 0.972 |
| `en` | clear | `vectors` | 36 | 0.917 | 0.972 | 1.000 | 0.951 |
| `en` | clear | `words` | 36 | 0.361 | 0.556 | 0.750 | 0.487 |
| `en` | exact | `both` | 10 | 0.900 | 1.000 | 1.000 | 0.950 |
| `en` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `en` | exact | `words` | 10 | 0.800 | 0.800 | 0.900 | 0.825 |
| `en` | follow-up | `both` | 14 | 0.929 | 1.000 | 1.000 | 0.952 |
| `en` | follow-up | `vectors` | 14 | 0.929 | 1.000 | 1.000 | 0.964 |
| `en` | follow-up | `words` | 14 | 0.071 | 0.143 | 0.357 | 0.142 |
| `tr` | all | `both` | 60 | 0.867 | 0.967 | 0.983 | 0.920 |
| `tr` | all | `vectors` | 60 | 0.900 | 0.967 | 1.000 | 0.939 |
| `tr` | all | `words` | 60 | 0.433 | 0.600 | 0.650 | 0.513 |
| `tr` | clear | `both` | 36 | 0.861 | 1.000 | 1.000 | 0.931 |
| `tr` | clear | `vectors` | 36 | 0.917 | 1.000 | 1.000 | 0.958 |
| `tr` | clear | `words` | 36 | 0.389 | 0.639 | 0.667 | 0.496 |
| `tr` | exact | `both` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `tr` | exact | `vectors` | 10 | 1.000 | 1.000 | 1.000 | 1.000 |
| `tr` | exact | `words` | 10 | 0.800 | 0.900 | 1.000 | 0.867 |
| `tr` | follow-up | `both` | 14 | 0.786 | 0.857 | 0.929 | 0.836 |
| `tr` | follow-up | `vectors` | 14 | 0.786 | 0.857 | 1.000 | 0.848 |
| `tr` | follow-up | `words` | 14 | 0.286 | 0.286 | 0.357 | 0.304 |
