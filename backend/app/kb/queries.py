"""Requêtes de lecture sur la base de connaissances (utilisées par l'API et, plus tard, par le LLM)."""
from __future__ import annotations

import json
import sqlite3
from functools import lru_cache
from urllib.parse import quote

from app import config

KIND_ORDER = ("conflict", "battle", "event", "birth", "death")


@lru_cache(maxsize=1)
def _uri() -> str:
    return f"file:{config.DB_PATH.as_posix()}?mode=ro"


def db() -> sqlite3.Connection:
    con = sqlite3.connect(_uri(), uri=True, check_same_thread=False)
    con.row_factory = sqlite3.Row
    return con


def _continuity_clause(continuity: str, col: str = "continuity") -> tuple[str, list]:
    if continuity in ("canon", "legends"):
        return f"{col} = ?", [continuity]
    return f"{col} IN ('canon','legends')", []


def wiki_url(title: str) -> str:
    return config.WIKI_BASE_URL + quote(title.replace(" ", "_"), safe="/:()',")


def events(
    con: sqlite3.Connection,
    *,
    date_from: float,
    date_to: float,
    continuity: str = "canon",
    kinds: list[str] | None = None,
    article_id: int | None = None,
    limit: int = 1500,
) -> dict:
    where, params = _continuity_clause(continuity, "e.continuity")
    where += " AND e.date_end >= ? AND e.date_start <= ?"
    params += [date_from, date_to]
    if kinds:
        where += f" AND e.kind IN ({','.join('?' * len(kinds))})"
        params += kinds
    if article_id is not None:
        # événements de l'entité + événements qui la mentionnent
        title = con.execute("SELECT title FROM articles WHERE id=?", (article_id,)).fetchone()
        where += " AND (e.article_id = ? OR e.links LIKE ?)"
        params += [article_id, f'%"{title[0] if title else ""}"%']
    total = con.execute(f"SELECT count(*) FROM events e WHERE {where}", params).fetchone()[0]
    # Si trop d'événements, on garde en priorité ceux qui ont une fiche (batailles, guerres…)
    rows = con.execute(
        f"""SELECT e.id, e.kind, e.title, e.description, e.date_start, e.date_end, e.precision,
                   e.continuity, e.article_id, e.place_id, p.name AS place_name
            FROM events e LEFT JOIN articles p ON p.id = e.place_id
            WHERE {where}
            ORDER BY (e.kind IN ('conflict','battle')) DESC, (e.article_id IS NOT NULL) DESC,
                     e.date_start
            LIMIT ?""",
        params + [limit],
    ).fetchall()
    return {"total": total, "returned": len(rows), "items": [dict(r) for r in rows]}


def event_density(con: sqlite3.Connection, continuity: str, bucket: int = 1) -> list[dict]:
    where, params = _continuity_clause(continuity)
    rows = con.execute(
        f"SELECT CAST(date_start / ? AS INTEGER) * ? AS y, count(*) n FROM events WHERE {where} GROUP BY y ORDER BY y",
        [bucket, bucket] + params,
    ).fetchall()
    return [dict(r) for r in rows]


def article(con: sqlite3.Connection, article_id: int) -> dict | None:
    a = con.execute("SELECT * FROM articles WHERE id=?", (article_id,)).fetchone()
    if not a:
        return None
    out = dict(a)
    out["attrs"] = json.loads(out["attrs"] or "{}")
    out["eras"] = json.loads(out["eras"] or "[]")
    out["url"] = wiki_url(a["title"])
    rel = con.execute(
        """SELECT r.field, r.dst_title, r.dst_id, d.name AS dst_name, d.category AS dst_category
           FROM relations r LEFT JOIN articles d ON d.id = r.dst_id
           WHERE r.src_id=? ORDER BY r.field, r.ord""",
        (article_id,),
    ).fetchall()
    relations: dict[str, list] = {}
    for r in rel:
        relations.setdefault(r["field"], []).append(
            {"id": r["dst_id"], "name": r["dst_name"] or r["dst_title"].split("/")[0], "category": r["dst_category"]}
        )
    out["relations"] = relations
    out["events"] = [
        dict(r)
        for r in con.execute(
            "SELECT id, kind, title, date_start, date_end, precision FROM events WHERE article_id=? ORDER BY date_start",
            (article_id,),
        )
    ]
    place = con.execute("SELECT * FROM places WHERE article_id=?", (article_id,)).fetchone()
    out["place"] = dict(place) if place else None
    # autre continuité du même sujet ('Tatooine' <-> 'Tatooine/Legends')
    other_title = a["name"] + "/Legends" if a["continuity"] == "canon" else a["name"]
    other = con.execute(
        "SELECT id, continuity FROM articles WHERE title IN (?, ?) AND id != ?",
        (other_title, a["name"] + "/Canon", article_id),
    ).fetchone()
    out["other_continuity"] = dict(other) if other else None
    return out


def event(con: sqlite3.Connection, event_id: int) -> dict | None:
    e = con.execute(
        """SELECT e.*, s.title AS source_title, p.name AS place_name FROM events e
           LEFT JOIN articles s ON s.id = e.source_id LEFT JOIN articles p ON p.id = e.place_id
           WHERE e.id=?""",
        (event_id,),
    ).fetchone()
    if not e:
        return None
    out = dict(e)
    links = json.loads(out.pop("links") or "[]")
    found = []
    for t in links[:25]:
        r = con.execute("SELECT id, name, category, continuity FROM articles WHERE title=?", (t,)).fetchone()
        if r:
            found.append(dict(r))
    out["links"] = found
    out["source_url"] = wiki_url(out["source_title"]) if out.get("source_title") else None
    return out


def search_entities(con: sqlite3.Connection, q: str, continuity: str = "both", limit: int = 12) -> list[dict]:
    """Autocomplétion : alias commençant par q, puis contenant q ; entités riches d'abord."""
    q = q.strip()
    if len(q) < 2:
        return []
    where, params = _continuity_clause(continuity, "a.continuity")
    rows = con.execute(
        f"""SELECT a.id, a.name, a.category, a.continuity, a.type, min(al.alias) AS matched,
                   max(lower(al.alias) LIKE lower(?) || '%') AS prefix
            FROM aliases al JOIN articles a ON a.id = al.article_id
            WHERE lower(al.alias) LIKE '%' || lower(?) || '%' AND {where}
            GROUP BY a.id
            ORDER BY prefix DESC, (a.category != 'other') DESC, a.n_chars DESC
            LIMIT ?""",
        [q, q] + params + [limit],
    ).fetchall()
    return [dict(r) for r in rows]
