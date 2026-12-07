# Results — 20261205_postfix

Model `gemma4:12b` · judge `gemma4:12b` · 51 cases · 3 trials per task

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
| 2 · Agent (tools, dense search) | 97 % | 95 % / 95 % | 84 % | 100 % | 3 % | 86 % | — | — | 4337 | 2.73 | 130.9 |
| 3 · Agent + advanced RAG (hybrid + rerank) | 100 % | 97 % / 97 % | 79 % | 100 % | 0 % | 71 % | — | — | 4198 | 2.69 | 120.6 |
