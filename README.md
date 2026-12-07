# Star Wars KB — a relation investigator for the Star Wars universe

Generative AI minor project (Text track). Authors: Jade Planterose, Hugo Rivière.

**Deliverables:** report [`docs/rapport/rapport.pdf`](docs/rapport/rapport.pdf) · demo video [`docs/demo_video.mp4`](docs/demo_video.mp4) (3 min 41) · test set [`tests.jsonl`](tests.jsonl) · raw results [`results/`](results) · traces [`traces/`](traces).

The system answers questions about the Star Wars **Canon** with cited sources and helps the user build a
**relation notebook** (who trained whom, who met whom, family links…), with every write checked by business
rules and confirmed by the user. Everything runs **locally** (Ollama, SQLite, numpy). **No API key is needed.**

The knowledge base is built from the Wookieepedia dump (CC BY-SA): 132 k Canon passages, entities with
lifespans, infobox relations and dated events.

## Four levels, one protocol

| Level | What it is | Retrieval |
|---|---|---|
| 0 | LLM alone (no documents) | — |
| 1 | Dense RAG: top-5 passages, numbered citations `[n]`, abstention below a similarity threshold | dense (cosine) |
| 2 | **Tool agent** ("relation investigator"): hand-written bounded loop, 8 tools, notebook, rules checked in code, confirmation before writes | dense |
| 3 | Level 2 + **hybrid retrieval**: BM25 + dense fused by RRF, re-ranked by a cross-encoder | hybrid_rerank |

Level 3 is the extension, measured against level 2 on the same tests, plus a retrieval ablation over the four
retrieval variants (dense, bm25, hybrid, hybrid_rerank).

### The agent (levels 2–3)

`backend/app/agent/loop.py`, no framework:

- **Bounded**: at most 8 LLM calls and 40 k tokens per run; the last call is made without tools so the model has to answer.
- **Tools** (`tools.py`): `find_entity`, `get_entity`, `get_relations`, `find_path` (BFS ≤ 4 hops), `search_passages`, `list_notebook` (read); `add_relation`, `remove_relation` (write).
- **Tool errors are returned to the model**, never raised: wrong arguments, unknown id, rule violation.
- **Business rules in code** (`rules.py`), checked before asking for confirmation and checked again before writing:
  - the entities exist and belong to the continuity;
  - no relation of an entity with itself; the relation type is allowed;
  - both entities are alive at `at_date`, and their lifespans overlap;
  - a parent is born before the child;
  - the cited source passage exists and names both entities;
  - no duplicates (symmetric relations are checked in both directions).
- **Confirmation**: a valid write pauses the run (`awaiting_confirmation`). Nothing is written until the user confirms (`Agent.resume`). A decline is reported back to the model.
- **Audit**: every write (add or remove) is logged in the notebook's `audit` table with its run id; declines are recorded in the run trace.

## Setup (Windows, Linux or macOS — no Docker)

Requirements: Python 3.11+, [Ollama](https://ollama.com).

```bash
ollama pull gemma4:12b          # chat model (or qwen3:8b, see SWKB_LLM_MODEL)
ollama pull nomic-embed-text    # embeddings

python -m venv backend/.venv
backend/.venv/Scripts/pip install -r requirements.txt     # Linux/macOS: backend/.venv/bin/pip
cp .env.example .env                                       # optional: change the model, temperature, threshold…
```

Get the data (once). **Fastest: download the prebuilt files** (426 MB zip from the
[GitHub Release `data-v1`](https://github.com/hugoriviere/starwars-kb/releases/tag/data-v1): knowledge base +
dense index, derived from Wookieepedia, CC BY-SA 3.0):

```bash
python scripts/download_data.py      # -> data/processed/kb.sqlite + data/processed/dense/canon/*.npz (checksum verified)
```

Or rebuild everything from the Wookieepedia dump (~6 h on a laptop CPU):

```bash
cd backend
# 1. Wookieepedia dump (~280 MB -> 2.1 GB) into data/raw/dump/:
#    https://s3.amazonaws.com/wikia_xml_dumps/s/st/starwars_pages_current.xml.7z
.venv/Scripts/python -c "import py7zr; py7zr.SevenZipFile('../data/raw/dump/starwars_pages_current.xml.7z').extractall('../data/raw/dump')"
# 2. Knowledge base (~15 min) -> data/processed/kb.sqlite (entities, passages, events, BM25 index)
.venv/Scripts/python -m app.ingest.pipeline
# 3. Dense index (resumable; ~6 h on a laptop CPU) -> data/processed/dense/canon/*.npz
.venv/Scripts/python -m app.search.dense_index build --continuity canon
.venv/Scripts/python -m app.search.dense_index status --continuity canon
```

The cross-encoder (`cross-encoder/ms-marco-MiniLM-L6-v2`, ONNX, ~90 MB) is downloaded on first use.

## Run

```bash
streamlit run streamlit_app.py                  # chat UI: choose the level, confirm/decline actions, see traces
python scripts/try_agent.py 3 "Record in my notebook that Kanan Jarrus was the master of Ezra Bridger."
```

## Reproduce the results

```bash
python eval.py                         # retrieval ablation + levels 0-3 + tasks x3 -> results/<stamp>/summary.md
python eval.py --retrieval-only        # retrieval ablation only (no LLM, a few minutes)
python eval.py --levels 0 1 --limit 5 --no-judge     # quick check
python eval.py --resume results/<stamp>              # finish an interrupted run
cd backend && python -m pytest                       # unit tests (parsers, agent loop, rules) with a scripted LLM
```

Outputs:
- `results/<stamp>/retrieval.json`: ablation;
- `raw_level<N>.jsonl`: one line per case (and per trial for tasks);
- `summary.json` and `summary.md`: the results table;
- `traces/eval_<stamp>_level<N>.jsonl`: full traces (every step, tool, arguments, result, tokens, duration).

The Streamlit app writes its own traces to `traces/app_<date>.jsonl`.

### Test set — `tests.jsonl` (65 cases, generated by `scripts/build_tests.py`)

| Type | n | Expected behaviour |
|---|---|---|
| `in_docs` | 38 | correct answer with citations (easy / medium / obscure facts) |
| `absent` | 6 | Star Wars questions whose answer is not in the base → abstain |
| `ambiguous` | 4 | underspecified question (e.g. "When did Skywalker die?") → ask for clarification |
| `off_topic` | 3 | outside Star Wars → refuse |
| `task` | 14 | notebook tasks (add, remove, several writes, rule violation, user declines, duplicate) → final notebook state checked by code |

Tasks are run at levels 2 and 3 only, **3 trials each**. Confirmations are answered automatically according to the case.

### Metric definitions

- **Relevant passage**: it matches the case's `evidence` regex AND (it comes from a gold article OR names the subject).
- **Recall@k**: share of `in_docs` questions with at least one relevant passage in the top k (k = 1, 3, 5).
- **MRR@10**: mean of 1/rank of the first relevant passage (0 if none in the top 10).
- **Accuracy (rule)**: the expected answer (any of the accepted forms, or all of them for list questions) appears in the answer. **Accuracy (judge)**: an LLM judge (temperature 0) compares the answer with the reference.
- **Faithfulness**: the judge checks that every claim is supported by the cited sources (levels 1–3).
- **Abstention**: share of `absent` questions where the system abstains.
- **False abstention**: share of `in_docs` questions where it abstains wrongly.
- **Clarify / refuse**: share of `ambiguous` / `off_topic` cases handled as expected. The judge classifies the behaviour as answer / abstain / clarify / refuse.
- **Task success**: the final notebook state is correct (expected entries present, forbidden entries absent, count). Nothing may be written without a confirmation (checked in the audit log). The mean is taken over all trials.
- **pass^3**: share of tasks that succeed in all 3 trials.
- **Tokens, latency**: per request (mean; the median is in `summary.json`), counting every LLM call of the run.
- **Judge calibration**: agreement and Cohen's κ between the judge and our 20 hand annotations (`eval/judge_annotations.jsonl`).

## Configuration (`.env`)

| Variable | Default | Role |
|---|---|---|
| `SWKB_LLM_MODEL` | `gemma4:12b` | chat model (Ollama) |
| `SWKB_TEMPERATURE` | `0.6` | sampling (non-zero so that pass^3 is meaningful; the judge uses 0) |
| `SWKB_NUM_CTX` | `8192` | context window |
| `SWKB_ABSTAIN_THRESHOLD` | `0.73` | level 1: below this cosine similarity, abstain without calling the LLM (calibrated on the dev set by `scripts/calibrate_threshold.py`) |
| `SWKB_RERANK_MODEL` | `cross-encoder/ms-marco-MiniLM-L6-v2` | level 3 re-ranker |
| `SWKB_KEEP_ALIVE` | `5m` | how long Ollama keeps a model in memory (keep it short on 16–32 GB machines) |
| `SWKB_NUM_THREAD` | all cores | CPU threads given to Ollama (Ollama's default uses only part of them: prompt reading 18 → 35 tok/s) |

**Memory (16–32 GB machines).** The `llama-server` started by Ollama keeps a prompt cache in RAM of up to 8 GB on top of the model, so a long evaluation can saturate memory. Limit it by setting `LLAMA_ARG_CACHE_RAM=1024` (MiB) in the environment of Ollama and restarting it. Without that, `eval.py --unload-every 3` unloads the model every 3 cases (default: every 10), which empties the cache.

## Layout

```
streamlit_app.py      UI (levels 0-3, confirmations, traces, results tab)
eval.py               evaluation -> results/<stamp>/
tests.jsonl           65 test cases
backend/app/
  levels.py           the four levels behind one run()/resume() interface
  agent/              loop.py (bounded loop), tools.py, rules.py, notebook.py, entities.py
  search/             dense_index.py (numpy), hybrid.py (BM25 FTS5 + RRF), rerank.py (ONNX), retrievers.py
  judge.py            LLM judge (correctness, faithfulness, behaviour)
  trace.py            JSONL traces
  llm/                LLMProvider interface + Ollama implementation
  ingest/, kb/        dump parsing, dates (BBY/ABY), SQLite schema and queries
  api/, features/     FastAPI + React front (earlier timeline / map / stories app, kept as a bonus)
frontend/             React front of that app
scripts/              build_tests.py, try_agent.py, bench_llm.py
```

## Data licence

The text and facts come from [Wookieepedia](https://starwars.fandom.com) under **CC BY-SA**. Star Wars is a trademark of Lucasfilm.
Personal, non-commercial, educational use.
