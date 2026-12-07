"""Point d'entrée unique de la recherche de passages, avec les 4 variantes comparées :

    dense          embeddings nomic-embed-text, similarité cosinus exacte (niveaux 1 et 2)
    bm25           mots-clés, SQLite FTS5 (ablation)
    hybrid         dense + BM25 fusionnés par Reciprocal Rank Fusion (ablation)
    hybrid_rerank  hybride, puis cross-encoder sur les 30 premiers candidats (niveau 3)

Chaque Hit garde le score de son retriever ; `retrieve` renvoie aussi `best_dense`,
la meilleure similarité cosinus, qui sert au seuil d'abstention du niveau 1.
"""
from __future__ import annotations

import sqlite3
from dataclasses import dataclass, field

from app.search import dense_index, rerank
from app.search.hybrid import RRF_K, Hit, bm25

MODES = ("dense", "bm25", "hybrid", "hybrid_rerank")
CANDIDATES = 30  # candidats envoyés au cross-encoder


@dataclass
class Retrieval:
    mode: str
    hits: list[Hit]
    best_dense: float | None = None  # meilleure similarité cosinus (si la recherche dense a tourné)
    timings: dict = field(default_factory=dict)


def _hits(con: sqlite3.Connection, ranked: list[tuple[int, float, tuple[str, ...]]]) -> list[Hit]:
    if not ranked:
        return []
    ids = [pid for pid, _, _ in ranked]
    rows = {
        r[0]: r
        for r in con.execute(
            f"""SELECT p.id, p.article_id, p.section, p.text, a.name, a.continuity
                FROM passages p JOIN articles a ON a.id = p.article_id WHERE p.id IN ({','.join('?' * len(ids))})""",
            ids,
        )
    }
    return [
        Hit(pid, rows[pid][1], rows[pid][4], rows[pid][2], rows[pid][3], rows[pid][5], round(score, 4), src)
        for pid, score, src in ranked
        if pid in rows
    ]


def retrieve(con: sqlite3.Connection, q: str, mode: str = "dense", continuity: str = "canon", k: int = 5) -> Retrieval:
    import time

    if mode not in MODES:
        raise ValueError(f"unknown retrieval mode {mode!r}, expected one of {MODES}")
    t0 = time.perf_counter()
    timings: dict = {}
    best_dense = None
    dense_hits: list[tuple[int, float]] = []
    bm25_ids: list[int] = []
    if mode != "bm25":
        dense_hits = dense_index.search(q, continuity, 40)
        best_dense = round(dense_hits[0][1], 4) if dense_hits else 0.0
        timings["dense_s"] = round(time.perf_counter() - t0, 3)
    if mode != "dense":
        t1 = time.perf_counter()
        bm25_ids = bm25(con, q, continuity, 40)
        timings["bm25_s"] = round(time.perf_counter() - t1, 3)

    if mode == "dense":
        ranked = [(pid, s, ("dense",)) for pid, s in dense_hits[:k]]
        return Retrieval(mode, _hits(con, ranked), best_dense, timings)
    if mode == "bm25":
        ranked = [(pid, 1.0 / (rank + 1), ("bm25",)) for rank, pid in enumerate(bm25_ids[:k])]
        return Retrieval(mode, _hits(con, ranked), None, timings)

    # Reciprocal Rank Fusion : score = somme des 1/(60 + rang) sur les deux listes
    scores: dict[int, float] = {}
    srcs: dict[int, set[str]] = {}
    for name, ids in (("dense", [pid for pid, _ in dense_hits]), ("bm25", bm25_ids)):
        for rank, pid in enumerate(ids):
            scores[pid] = scores.get(pid, 0.0) + 1.0 / (RRF_K + rank + 1)
            srcs.setdefault(pid, set()).add(name)
    fused = sorted(scores, key=scores.get, reverse=True)
    if mode == "hybrid":
        ranked = [(pid, scores[pid], tuple(sorted(srcs[pid]))) for pid in fused[:k]]
        return Retrieval(mode, _hits(con, ranked), best_dense, timings)

    t2 = time.perf_counter()
    cands = _hits(con, [(pid, scores[pid], tuple(sorted(srcs[pid]))) for pid in fused[:CANDIDATES]])
    ce = rerank.scores(q, [dense_index.passage_text(h.title, h.section, h.text) for h in cands])
    order = sorted(range(len(cands)), key=lambda i: -ce[i])[:k]
    timings["rerank_s"] = round(time.perf_counter() - t2, 3)
    out = []
    for i in order:
        h = cands[i]
        h.score = round(ce[i], 3)
        h.sources = h.sources + ("rerank",)
        out.append(h)
    return Retrieval(mode, out, best_dense, timings)
