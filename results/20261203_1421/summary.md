# Results — 20261203_1421

Model `gemma4:12b` · judge `gemma4:12b` · 65 cases · 3 trials per task

## Retrieval ablation (in-docs questions)

| Retriever | Recall@1 | Recall@3 | Recall@5 | MRR@10 | s/query |
|---|---|---|---|---|---|
| dense | 82 % | 95 % | 97 % | 0.884 | 2.67 |
| bm25 | 63 % | 82 % | 84 % | 0.739 | 0.36 |
| hybrid | 84 % | 95 % | 97 % | 0.900 | 2.98 |
| hybrid_rerank | 79 % | 97 % | 100 % | 0.887 | 3.58 |

## Levels

| Level | Recall@5 | Accuracy (rule / judge) | Faithfulness | Abstention | False abst. | Clarify/refuse | Task success | pass^3 | Tokens/req | LLM calls | Latency (s) |
|---|---|---|---|---|---|---|---|---|---|---|---|
| 0 · LLM only | — | 16 % / 26 % | — | 67 % | 24 % | 86 % | — | — | 201 | 1 | 12.4 |
| 1 · RAG (dense) | 97 % | 90 % / 92 % | 100 % | 100 % | 8 % | 29 % | — | — | 944 | 0.86 | 70.7 |
| 2 · Agent (tools, dense search) | 97 % | 87 % / 87 % | 66 % | 100 % | 5 % | 71 % | 88 % | 79 % | 6583 | 3.38 | 181.1 |
| 3 · Agent + advanced RAG (hybrid + rerank) | 100 % | 97 % / 97 % | 83 % | 100 % | 0 % | 71 % | 93 % | 86 % | 7282 | 3.61 | 160.2 |

Judge calibration vs human labels: {'n': 20, 'agreement': 0.85, 'cohen_kappa': 0.737}
