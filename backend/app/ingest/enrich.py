"""Enrichissements calculés sur une base déjà construite (rapides, relançables seuls).

    python -m app.ingest.enrich

- event_places : lieux associés à chaque événement (champ place + lieux cités dans le texte)
- grid_cells   : région dominante de chaque case de la grille galactique (fond de carte)
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
from collections import Counter, defaultdict

from app import config
from app.ingest.wikitext import display_title
from app.kb.schema import connect

GRID_RE = re.compile(r"^([A-Z])-(\d{1,2})$")

ENRICH_SCHEMA = """
DROP TABLE IF EXISTS event_places;
CREATE TABLE event_places (
    event_id  INTEGER NOT NULL REFERENCES events(id),
    place_id  INTEGER NOT NULL REFERENCES articles(id),
    PRIMARY KEY (event_id, place_id)
);
CREATE INDEX idx_event_places_place ON event_places(place_id);

DROP TABLE IF EXISTS grid_cells;
CREATE TABLE grid_cells (
    continuity TEXT NOT NULL,
    grid       TEXT NOT NULL,
    col        INTEGER NOT NULL,
    row        INTEGER NOT NULL,
    region     TEXT,
    n_places   INTEGER NOT NULL,
    PRIMARY KEY (continuity, grid)
);
"""


def grid_to_colrow(grid: str) -> tuple[int, int] | None:
    m = GRID_RE.match(grid or "")
    return (ord(m.group(1)) - ord("A") + 1, int(m.group(2))) if m else None


def event_places(con: sqlite3.Connection) -> int:
    place_ids = {
        r[0]: r[1]
        for r in con.execute(
            "SELECT a.title, a.id FROM articles a JOIN places p ON p.article_id = a.id"
        )
    }
    rows: set[tuple[int, int]] = set()
    for eid, place_id, links in con.execute("SELECT id, place_id, links FROM events"):
        if place_id:
            rows.add((eid, place_id))
        for t in json.loads(links or "[]"):
            pid = place_ids.get(t)
            if pid:
                rows.add((eid, pid))
    con.executemany("INSERT INTO event_places VALUES (?,?)", sorted(rows))
    return len(rows)


def grid_cells(con: sqlite3.Connection) -> int:
    votes: dict[tuple[str, str], Counter] = defaultdict(Counter)
    counts: Counter = Counter()
    for cont, grid, region in con.execute(
        """SELECT a.continuity, p.grid, p.region FROM places p JOIN articles a ON a.id = p.article_id
           WHERE p.grid IS NOT NULL AND a.continuity IN ('canon','legends')"""
    ):
        counts[(cont, grid)] += 1
        if region:
            votes[(cont, grid)][display_title(region)] += 1
    out = []
    for (cont, grid), n in counts.items():
        cr = grid_to_colrow(grid)
        if not cr:
            continue
        region = votes[(cont, grid)].most_common(1)[0][0] if votes[(cont, grid)] else None
        out.append((cont, grid, cr[0], cr[1], region, n))
    con.executemany("INSERT INTO grid_cells VALUES (?,?,?,?,?,?)", out)
    return len(out)


def run(con: sqlite3.Connection) -> dict:
    t0 = time.perf_counter()
    con.executescript(ENRICH_SCHEMA)
    stats = {"event_places": event_places(con), "grid_cells": grid_cells(con)}
    con.commit()
    stats["seconds_enrich"] = round(time.perf_counter() - t0, 1)
    return stats


if __name__ == "__main__":
    c = connect(config.DB_PATH)
    print(run(c))
    c.close()
