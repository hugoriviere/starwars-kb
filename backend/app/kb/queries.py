"""Requêtes de lecture sur la base de connaissances (utilisées par l'API et, plus tard, par le LLM)."""
from __future__ import annotations

import json
import sqlite3
from contextlib import contextmanager
from functools import lru_cache
from typing import Iterator
from urllib.parse import quote

from app import config

KIND_ORDER = ("conflict", "battle", "event", "birth", "death")


@lru_cache(maxsize=1)
def _uri() -> str:
    return f"file:{config.DB_PATH.as_posix()}?mode=ro"


@contextmanager
def db() -> Iterator[sqlite3.Connection]:
    """Connexion en lecture seule, fermée en sortie de bloc."""
    con = sqlite3.connect(_uri(), uri=True, check_same_thread=False)
    con.row_factory = sqlite3.Row
    try:
        yield con
    finally:
        con.close()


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


# --- Carte -----------------------------------------------------------------

def _jitter(article_id: int, salt: int) -> float:
    """Position stable (pseudo-aléatoire) dans la case de grille, entre 0.12 et 0.88."""
    h = (article_id * 2654435761 + salt * 40503) % 1000
    return 0.12 + 0.76 * h / 1000


def map_places(con: sqlite3.Connection, continuity: str = "canon") -> list[dict]:
    where, params = _continuity_clause(continuity, "a.continuity")
    rows = con.execute(
        f"""SELECT a.id, a.name, a.type, a.continuity, a.n_chars, p.grid, p.grid_source,
                   p.region, p.sector, p.system,
                   (SELECT count(*) FROM event_places ep WHERE ep.place_id = a.id) AS n_events
            FROM places p JOIN articles a ON a.id = p.article_id
            WHERE p.grid IS NOT NULL AND {where}""",
        params,
    ).fetchall()
    out = []
    for r in rows:
        col, row = ord(r["grid"][0]) - 64, int(r["grid"].split("-")[1])
        out.append({
            "id": r["id"], "name": r["name"], "type": r["type"], "continuity": r["continuity"],
            "grid": r["grid"], "grid_source": r["grid_source"],
            "region": r["region"].split("/")[0] if r["region"] else None,
            "sector": r["sector"].split("/")[0] if r["sector"] else None,
            "x": col - 1 + _jitter(r["id"], 1), "y": row - 1 + _jitter(r["id"], 2),
            "weight": r["n_chars"], "n_events": r["n_events"],
        })
    return out


def map_cells(con: sqlite3.Connection, continuity: str = "canon") -> list[dict]:
    where, params = _continuity_clause(continuity)
    return [dict(r) for r in con.execute(f"SELECT * FROM grid_cells WHERE {where}", params)]


def map_routes(con: sqlite3.Connection, continuity: str = "canon") -> list[dict]:
    where, params = _continuity_clause(continuity, "a.continuity")
    grid = {
        r[0]: r[1]
        for r in con.execute("SELECT article_id, grid FROM places WHERE grid IS NOT NULL")
    }
    routes = []
    for a in con.execute(f"SELECT id, name, continuity FROM articles a WHERE type='TradeRoute' AND {where}", params):
        rel = con.execute(
            "SELECT field, dst_id FROM relations WHERE src_id=? AND field IN ('endpoints','otherobjects','transitpoints') ORDER BY field, ord",
            (a["id"],),
        ).fetchall()
        ends = [r["dst_id"] for r in rel if r["field"] == "endpoints"]
        mids = [r["dst_id"] for r in rel if r["field"] in ("otherobjects", "transitpoints")]
        seq = mids if len(mids) >= 2 else ends
        if mids and ends and ends[-1] not in mids:
            seq = mids + [ends[-1]]
        pts, last = [], None
        for pid in seq:
            g = grid.get(pid)
            if not g or g == last:
                continue
            col, row = ord(g[0]) - 64, int(g.split("-")[1])
            pts.append([col - 0.5, row - 0.5])
            last = g
        if len(pts) >= 2:
            routes.append({"id": a["id"], "name": a["name"], "continuity": a["continuity"], "points": pts})
    return routes


def map_activity(con: sqlite3.Connection, date_from: float, date_to: float, continuity: str = "canon") -> list[dict]:
    where, params = _continuity_clause(continuity, "e.continuity")
    return [
        dict(r)
        for r in con.execute(
            f"""SELECT ep.place_id, count(*) AS n FROM event_places ep JOIN events e ON e.id = ep.event_id
                WHERE {where} AND e.date_end >= ? AND e.date_start <= ? GROUP BY ep.place_id""",
            params + [date_from, date_to],
        )
    ]
