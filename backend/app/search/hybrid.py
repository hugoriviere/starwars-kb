"""Recherche hybride : mots-clés (BM25 / SQLite FTS5) + sens (embeddings / Qdrant),
fusionnés par Reciprocal Rank Fusion. Fonctionne en mode BM25 seul si Qdrant
ou le modèle d'embedding ne sont pas disponibles."""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass

STOPWORDS = {
    "a", "an", "the", "of", "in", "on", "at", "to", "for", "is", "was", "were", "are", "be", "by", "with",
    "who", "what", "when", "where", "why", "how", "which", "did", "do", "does", "and", "or", "from", "that",
    "this", "his", "her", "their", "its", "as", "it", "he", "she", "they", "about", "tell", "me",
}
RRF_K = 60


@dataclass
class Hit:
    passage_id: int
    article_id: int
    title: str
    section: str
    text: str
    continuity: str
    score: float
    sources: tuple[str, ...]


def _fts_query(q: str, mode: str) -> str | None:
    words = [w for w in re.findall(r"[\w'-]+", q.lower()) if w not in STOPWORDS and len(w) > 1]
    if not words:
        return None
    terms = [f'"{w.replace(chr(34), "")}"' for w in words]
    return (" AND " if mode == "and" else " OR ").join(terms)


def bm25(con: sqlite3.Connection, q: str, continuity: str, k: int) -> list[int]:
    cont_sql = "a.continuity = ?" if continuity in ("canon", "legends") else "a.continuity IN ('canon','legends')"
    params_c = [continuity] if continuity in ("canon", "legends") else []
    out: list[int] = []
    for mode in ("and", "or"):
        fq = _fts_query(q, mode)
        if not fq:
            return out
        rows = con.execute(
            f"""SELECT f.rowid FROM passages_fts f
                JOIN passages p ON p.id = f.rowid JOIN articles a ON a.id = p.article_id
                WHERE passages_fts MATCH ? AND {cont_sql}
                ORDER BY bm25(passages_fts, 1.0, 4.0, 1.0) LIMIT ?""",
            [fq] + params_c + [k],
        ).fetchall()
        for (rid,) in rows:
            if rid not in out:
                out.append(rid)
        if len(out) >= k // 2:
            break
    return out


def dense(q: str, continuity: str, k: int) -> list[int]:
    try:
        from qdrant_client.models import FieldCondition, Filter, MatchValue

        from app.llm.ollama import OllamaEmbedder
        from app.search.vector_index import COLLECTION, QUERY_PREFIX, client

        qc = client()
        if not qc.collection_exists(COLLECTION) or not qc.count(COLLECTION).count:
            return []  # index vectoriel pas encore construit : on évite un embedding inutile
        vec = OllamaEmbedder().embed([QUERY_PREFIX + q])[0]
        flt = (
            Filter(must=[FieldCondition(key="continuity", match=MatchValue(value=continuity))])
            if continuity in ("canon", "legends")
            else None
        )
        res = qc.query_points(COLLECTION, query=vec, query_filter=flt, limit=k, with_payload=False)
        return [int(p.id) for p in res.points]
    except Exception:  # Qdrant arrêté, collection absente, Ollama indisponible…
        return []


def search(con: sqlite3.Connection, q: str, continuity: str = "canon", k: int = 8, use_dense: bool = True) -> list[Hit]:
    lists = {"bm25": bm25(con, q, continuity, 40)}
    if use_dense:
        lists["dense"] = dense(q, continuity, 40)
    scores: dict[int, float] = {}
    sources: dict[int, set[str]] = {}
    for name, ids in lists.items():
        for rank, pid in enumerate(ids):
            scores[pid] = scores.get(pid, 0.0) + 1.0 / (RRF_K + rank + 1)
            sources.setdefault(pid, set()).add(name)
    best = sorted(scores, key=scores.get, reverse=True)[:k]
    if not best:
        return []
    rows = {
        r["id"]: r
        for r in con.execute(
            f"""SELECT p.id, p.article_id, p.section, p.text, a.name, a.continuity
                FROM passages p JOIN articles a ON a.id = p.article_id
                WHERE p.id IN ({','.join('?' * len(best))})""",
            best,
        )
    }
    return [
        Hit(pid, rows[pid]["article_id"], rows[pid]["name"], rows[pid]["section"], rows[pid]["text"],
            rows[pid]["continuity"], round(scores[pid], 4), tuple(sorted(sources[pid])))
        for pid in best
        if pid in rows
    ]
