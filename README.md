# Star Wars KB

Personal tool to explore the Star Wars universe (Canon + Legends):
**interactive timeline**, **galaxy map**, **questions & answers** with sources, **short stories** faithful to the lore.

The core is a structured knowledge base built from the Wookieepedia dump; the LLM (local, via Ollama) only reads it and writes.
Design notes and roadmap: `OneDrive/.../projet/RAG/PLAN.md`.

## Requirements

- Python 3.11+, Node 20+, Docker (for Qdrant), [Ollama](https://ollama.com)
- Ollama models: `ollama pull gemma4:12b` (or another chat model) and `ollama pull nomic-embed-text`

## First run

```bash
# 1. Backend dependencies
cd backend
python -m venv .venv
.venv/Scripts/pip install -r requirements.txt     # Windows (Linux/macOS: .venv/bin/pip)

# 2. Data: download + decompress the Wookieepedia dump (~280 MB -> 2.1 GB)
#    https://s3.amazonaws.com/wikia_xml_dumps/s/st/starwars_pages_current.xml.7z
#    into data/raw/dump/ then:
.venv/Scripts/python -c "import py7zr; py7zr.SevenZipFile('../data/raw/dump/starwars_pages_current.xml.7z').extractall('../data/raw/dump')"

# 3. Build the knowledge base (~15 min) -> data/processed/kb.sqlite
.venv/Scripts/python -m app.ingest.pipeline

# 4. (optional, long) semantic index — resumable, can run overnight
docker compose up -d                                # from the repo root
.venv/Scripts/python -m app.search.vector_index --continuity canon
```

## Run the app

```bash
cd backend && .venv/Scripts/uvicorn app.main:app --reload --port 8010   # http://localhost:8010/docs
cd frontend && npm install && npm run dev                      # http://localhost:5173
```

## Useful scripts

| Command | What it does |
|---|---|
| `python -m pytest` (in `backend/`) | Unit tests of the wikitext / date parsers |
| `python scripts/bench_llm.py <model>` | Speed, lore knowledge and tool calling of a local model |
| `python scripts/eval_qa.py [--retrieval-only]` | Scores the Q&A on `eval/questions.json` |
| `python -m app.ingest.enrich` | Recomputes event↔place links and the map background |

## Layout

```
backend/app/
  ingest/    dump reader, wikitext parsing, dates (BBY/ABY), pipeline, enrichment
  kb/        SQLite schema + read queries
  search/    BM25 (SQLite FTS5) + vectors (Qdrant), fused with RRF
  llm/       LLMProvider interface + Ollama implementation (swap for an API later)
  features/  qa/ (questions), stories/ (story generator)
  api/       FastAPI routes
frontend/src/components/   TimelineView, MapView, AskView, StoriesView, EntityPanel, SearchBox
eval/        Q&A test questions and results
```

## Licence of the data

Text and facts come from [Wookieepedia](https://starwars.fandom.com) under **CC BY-SA**. Star Wars is a trademark of Lucasfilm.
Personal, non-commercial use only — publishing this online would need a careful look at rights.
