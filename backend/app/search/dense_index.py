"""Index vectoriel local (numpy), sans serveur : remplace Qdrant pour le rendu.

    python -m app.search.dense_index build [--continuity canon] [--batch 32]
    python -m app.search.dense_index status

Pourquoi numpy plutôt qu'une base vectorielle : ~132 000 passages Canon x 768 dims
= ~400 Mo en float32 ; une recherche exacte (produit scalaire sur la matrice) prend
quelques dizaines de ms, sans Docker ni approximation (rappel exact, reproductible).

Construction reprenable : les vecteurs sont écrits par fichiers de SHARD passages
(data/processed/dense/<continuity>/shard_00000.npz) ; une relance saute les shards déjà
écrits. Embeddings calculés par Ollama (nomic-embed-text, natif ARM : ~6 passages/s).
"""
from __future__ import annotations

import argparse
import sqlite3
import time
from functools import lru_cache
from pathlib import Path

import numpy as np

from app import config

DENSE_DIR = config.DATA_DIR / "processed" / "dense"
SHARD = 2048
DOC_PREFIX = "search_document: "  # préfixes attendus par nomic-embed-text
QUERY_PREFIX = "search_query: "
MAX_CHARS = 2000  # ~500 tokens : au-delà, nomic tronque de toute façon à 2048 tokens et c'est plus lent


def passage_text(title: str, section: str | None, text: str) -> str:
    head = title if section in (None, "Introduction") else f"{title} — {section}"
    return f"{head}\n{text}"[:MAX_CHARS]


def _dir(continuity: str) -> Path:
    return DENSE_DIR / continuity


def ordered_passages(con: sqlite3.Connection, continuity: str) -> list[tuple]:
    """Ordre FIXE (par id) : un shard = toujours les mêmes passages, la reprise est sûre."""
    return con.execute(
        """SELECT p.id, p.section, p.text, a.name FROM passages p JOIN articles a ON a.id = p.article_id
           WHERE a.continuity = ? ORDER BY p.id""",
        (continuity,),
    ).fetchall()


def _embed_retry(emb, texts: list[str], tries: int = 6) -> list[list[float]]:
    """Ollama renvoie parfois 400/500 quand il charge ou décharge un autre modèle : on réessaie."""
    for k in range(tries):
        try:
            return emb.embed(texts)
        except Exception as e:  # noqa: BLE001
            if k == tries - 1:
                if len(texts) > 1:  # dernier recours : un par un, texte raccourci
                    return [_embed_retry(emb, [t[:1000]], 3)[0] for t in texts]
                raise
            print(f"  embed error ({e.__class__.__name__}), retry in {5 * (k + 1)} s", flush=True)
            time.sleep(5 * (k + 1))
    return []


def build(continuity: str, batch: int) -> None:
    from app.llm.ollama import OllamaEmbedder

    emb = OllamaEmbedder()
    out = _dir(continuity)
    out.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(config.DB_PATH)
    rows = ordered_passages(con, continuity)
    n_shards = (len(rows) + SHARD - 1) // SHARD
    t0, done = time.perf_counter(), 0
    for s in range(n_shards):
        path = out / f"shard_{s:05d}.npz"
        if path.exists():
            continue
        chunk = rows[s * SHARD : (s + 1) * SHARD]
        vecs: list[list[float]] = []
        for i in range(0, len(chunk), batch):
            vecs += _embed_retry(emb, [DOC_PREFIX + passage_text(r[3], r[1], r[2]) for r in chunk[i : i + batch]])
        mat = np.asarray(vecs, dtype=np.float32)
        mat /= np.linalg.norm(mat, axis=1, keepdims=True) + 1e-12
        tmp = path.with_suffix(".tmp.npz")
        np.savez(tmp, ids=np.array([r[0] for r in chunk], dtype=np.int64), vecs=mat.astype(np.float16))
        tmp.replace(path)
        done += len(chunk)
        rate = done / (time.perf_counter() - t0)
        left = sum(1 for k in range(s + 1, n_shards) if not (out / f"shard_{k:05d}.npz").exists()) * SHARD
        print(f"shard {s + 1}/{n_shards}  {rate:5.1f} p/s  ~{left / rate / 3600:4.1f} h left", flush=True)
    print("done:", status(continuity))


def status(continuity: str) -> dict:
    con = sqlite3.connect(config.DB_PATH)
    total = con.execute(
        "SELECT count(*) FROM passages p JOIN articles a ON a.id=p.article_id WHERE a.continuity=?", (continuity,)
    ).fetchone()[0]
    shards = sorted(_dir(continuity).glob("shard_?????.npz"))
    n = sum(len(np.load(p)["ids"]) for p in shards)
    return {"continuity": continuity, "indexed": n, "total": total, "complete": n >= total}


@lru_cache(maxsize=2)
def load(continuity: str) -> tuple[np.ndarray, np.ndarray]:
    shards = sorted(_dir(continuity).glob("shard_?????.npz"))
    if not shards:
        return np.zeros(0, dtype=np.int64), np.zeros((0, 768), dtype=np.float32)
    parts = [np.load(p) for p in shards]
    ids = np.concatenate([p["ids"] for p in parts])
    vecs = np.concatenate([p["vecs"] for p in parts]).astype(np.float32)
    return ids, vecs


@lru_cache(maxsize=512)
def embed_query(q: str) -> tuple[float, ...]:
    from app.llm.ollama import OllamaEmbedder

    v = np.asarray(OllamaEmbedder().embed([QUERY_PREFIX + q])[0], dtype=np.float32)
    return tuple(v / (np.linalg.norm(v) + 1e-12))


def search(q: str, continuity: str, k: int) -> list[tuple[int, float]]:
    """k plus proches passages (similarité cosinus exacte)."""
    conts = ["canon", "legends"] if continuity == "both" else [continuity]
    hits: list[tuple[int, float]] = []
    qv = None
    for c in conts:
        ids, vecs = load(c)
        if not len(ids):
            continue
        if qv is None:
            qv = np.asarray(embed_query(q), dtype=np.float32)
        sims = vecs @ qv
        top = np.argpartition(-sims, min(k, len(sims) - 1))[:k]
        hits += [(int(ids[i]), float(sims[i])) for i in top]
    return sorted(hits, key=lambda h: -h[1])[:k]


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("cmd", choices=["build", "status"])
    ap.add_argument("--continuity", default="canon", choices=["canon", "legends"])
    ap.add_argument("--batch", type=int, default=32)
    a = ap.parse_args()
    if a.cmd == "build":
        build(a.continuity, a.batch)
    else:
        print(status(a.continuity))
