"""Indexation vectorielle des passages dans Qdrant (reprenable, par priorité).

    python -m app.search.vector_index [--continuity canon] [--max N] [--batch 32]

Sur CPU, embedder les ~800 000 passages prend de longues heures : on indexe donc
par ordre de priorité (articles les plus importants d'abord) et on peut arrêter /
reprendre à tout moment — les passages déjà présents dans Qdrant sont sautés.
La recherche fonctionne déjà sans (BM25) ; les vecteurs l'améliorent progressivement.
"""
from __future__ import annotations

import argparse
import sqlite3
import time
from functools import lru_cache

from qdrant_client import QdrantClient
from qdrant_client.models import Distance, PointStruct, VectorParams

from app import config
from app.llm.ollama import OllamaEmbedder

COLLECTION = "passages"
QDRANT_URL = "http://localhost:6333"
DOC_PREFIX = "search_document: "  # préfixes attendus par nomic-embed-text
QUERY_PREFIX = "search_query: "


@lru_cache(maxsize=1)
def client() -> QdrantClient:
    """Client partagé : sa création coûte ~2 s (vérification de version du serveur)."""
    return QdrantClient(url=QDRANT_URL, timeout=30, check_compatibility=False)


def ensure_collection(qc: QdrantClient, dim: int) -> None:
    if not qc.collection_exists(COLLECTION):
        qc.create_collection(COLLECTION, vectors_config=VectorParams(size=dim, distance=Distance.COSINE))


def indexed_ids(qc: QdrantClient) -> set[int]:
    ids: set[int] = set()
    offset = None
    while True:
        points, offset = qc.scroll(COLLECTION, limit=10000, offset=offset, with_payload=False, with_vectors=False)
        ids.update(int(p.id) for p in points)
        if offset is None:
            return ids


def passage_text(title: str, section: str, text: str) -> str:
    head = title if section in (None, "Introduction") else f"{title} — {section}"
    return f"{head}\n{text}"


def run(continuity: str, max_passages: int | None, batch: int) -> None:
    emb = OllamaEmbedder()
    dim = len(emb.embed([DOC_PREFIX + "probe"])[0])
    qc = client()
    ensure_collection(qc, dim)
    done = indexed_ids(qc)
    con = sqlite3.connect(config.DB_PATH)
    where = "a.continuity = ?" if continuity in ("canon", "legends") else "a.continuity IN ('canon','legends')"
    params = [continuity] if continuity in ("canon", "legends") else []
    # priorité : articles « riches » d'abord, et dans chaque article les premiers passages
    rows = con.execute(
        f"""SELECT p.id, p.article_id, p.section, p.text, a.name, a.continuity, a.category
            FROM passages p JOIN articles a ON a.id = p.article_id
            WHERE {where}
            ORDER BY (p.ord = 0) DESC, a.n_chars DESC, p.ord""",
        params,
    )
    todo, n, t0 = [], 0, time.perf_counter()

    def flush() -> None:
        nonlocal n
        vecs = emb.embed([DOC_PREFIX + passage_text(r[4], r[2], r[3])[:6000] for r in todo])
        qc.upsert(
            COLLECTION,
            [
                PointStruct(
                    id=r[0], vector=v,
                    payload={"article_id": r[1], "continuity": r[5], "category": r[6], "section": r[2]},
                )
                for r, v in zip(todo, vecs)
            ],
        )
        n += len(todo)
        todo.clear()
        rate = n / (time.perf_counter() - t0)
        if n % (batch * 20) == 0:
            print(f"  {n:>8} passages  {rate:5.1f}/s", flush=True)

    for r in rows:
        if r[0] in done:
            continue
        todo.append(r)
        if len(todo) >= batch:
            flush()
            if max_passages and n >= max_passages:
                break
    if todo:
        flush()
    print(f"done: {n} new passages in {time.perf_counter() - t0:.0f}s (total indexed ~{len(done) + n})")


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--continuity", default="canon", choices=["canon", "legends", "both"])
    ap.add_argument("--max", type=int, default=None)
    ap.add_argument("--batch", type=int, default=32)
    a = ap.parse_args()
    run(a.continuity, a.max, a.batch)
