# Results — 20261203_1328

Model `gemma4:12b` · judge `gemma4:12b` · 65 cases · 3 trials per task

## Retrieval ablation (in-docs questions)

| Retriever | Recall@1 | Recall@3 | Recall@5 | MRR@10 | s/query |
|---|---|---|---|---|---|
| dense | 82 % | 95 % | 97 % | 0.884 | 2.64 |
| bm25 | 63 % | 82 % | 84 % | 0.739 | 0.32 |
| hybrid | 84 % | 95 % | 97 % | 0.900 | 2.95 |
| hybrid_rerank | 79 % | 97 % | 100 % | 0.887 | 4.44 |

## Levels

| Level | Recall@5 | Accuracy (rule / judge) | Faithfulness | Abstention | False abst. | Clarify/refuse | Task success | pass^3 | Tokens/req | LLM calls | Latency (s) |
|---|---|---|---|---|---|---|---|---|---|---|---|
