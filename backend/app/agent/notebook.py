"""Carnet de relations de l'utilisateur : le seul état que l'agent peut modifier.

Base SQLite séparée (data/notebook.sqlite) : la base de connaissances reste en lecture
seule. Chaque carnet a un identifiant (`notebook_id`) : un par utilisateur dans l'app,
un par cas de test dans l'évaluation (état initial et final isolés et vérifiables).
Toute écriture est journalisée dans `audit` (qui, quoi, quand, run_id).
"""
from __future__ import annotations

import json
import sqlite3
import time
from pathlib import Path

from app import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS entries (
    id            INTEGER PRIMARY KEY AUTOINCREMENT,
    notebook_id   TEXT NOT NULL,
    relation      TEXT NOT NULL,
    src_id        INTEGER NOT NULL,
    src_name      TEXT NOT NULL,
    dst_id        INTEGER NOT NULL,
    dst_name      TEXT NOT NULL,
    at_date       REAL,
    source_passage_id INTEGER,
    note          TEXT,
    created_at    TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_entries_nb ON entries(notebook_id);
CREATE TABLE IF NOT EXISTS audit (
    ts            TEXT NOT NULL,
    notebook_id   TEXT NOT NULL,
    action        TEXT NOT NULL,
    payload       TEXT NOT NULL,
    run_id        TEXT
);
"""


def connect(path: Path | None = None) -> sqlite3.Connection:
    path = path or config.NOTEBOOK_DB
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path, check_same_thread=False)
    con.row_factory = sqlite3.Row
    con.executescript(SCHEMA)
    return con


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")


def list_entries(nb: sqlite3.Connection, notebook_id: str) -> list[dict]:
    return [
        dict(r)
        for r in nb.execute(
            "SELECT id, relation, src_id, src_name, dst_id, dst_name, at_date, source_passage_id, note "
            "FROM entries WHERE notebook_id=? ORDER BY id",
            (notebook_id,),
        )
    ]


def add(nb: sqlite3.Connection, notebook_id: str, e: dict, run_id: str | None = None) -> int:
    cur = nb.execute(
        """INSERT INTO entries (notebook_id, relation, src_id, src_name, dst_id, dst_name, at_date,
                                source_passage_id, note, created_at) VALUES (?,?,?,?,?,?,?,?,?,?)""",
        (notebook_id, e["relation"], e["src_id"], e["src_name"], e["dst_id"], e["dst_name"], e.get("at_date"),
         e.get("source_passage_id"), e.get("note"), _now()),
    )
    nb.execute("INSERT INTO audit VALUES (?,?,?,?,?)", (_now(), notebook_id, "add", json.dumps(e), run_id))
    nb.commit()
    return int(cur.lastrowid)


def remove(nb: sqlite3.Connection, notebook_id: str, entry_id: int, run_id: str | None = None) -> dict | None:
    row = nb.execute("SELECT * FROM entries WHERE id=? AND notebook_id=?", (entry_id, notebook_id)).fetchone()
    if not row:
        return None
    nb.execute("DELETE FROM entries WHERE id=?", (entry_id,))
    nb.execute("INSERT INTO audit VALUES (?,?,?,?,?)", (_now(), notebook_id, "remove", json.dumps(dict(row)), run_id))
    nb.commit()
    return dict(row)


def reset(nb: sqlite3.Connection, notebook_id: str, entries: list[dict] | None = None) -> None:
    """Vide le carnet (puis le pré-remplit) : sert à fixer l'état initial d'un cas de test."""
    nb.execute("DELETE FROM entries WHERE notebook_id=?", (notebook_id,))
    nb.commit()
    for e in entries or []:
        add(nb, notebook_id, e, run_id="setup")
