"""Schéma SQLite de la base de connaissances."""
import sqlite3
from pathlib import Path

SCHEMA = """
PRAGMA journal_mode = WAL;

-- Un article Wookieepedia = une entité (personnage, planète, bataille, livre…)
CREATE TABLE IF NOT EXISTS articles (
    id            INTEGER PRIMARY KEY,      -- page_id du wiki
    title         TEXT NOT NULL UNIQUE,     -- titre exact ('Tatooine/Legends')
    name          TEXT NOT NULL,            -- titre affichable ('Tatooine')
    continuity    TEXT NOT NULL,            -- canon | legends | real
    type          TEXT,                     -- template d'infobox ('Character', 'CelestialBody'…)
    category      TEXT,                     -- regroupement : character, place, event, organization…
    eras          TEXT,                     -- icônes d'ère du bandeau Top (JSON)
    summary       TEXT,                     -- premier paragraphe
    attrs         TEXT,                     -- infobox nettoyée (JSON {champ: [valeurs]})
    n_chars       INTEGER
);
CREATE INDEX IF NOT EXISTS idx_articles_name ON articles(name);
CREATE INDEX IF NOT EXISTS idx_articles_cat ON articles(category, continuity);

-- Noms alternatifs : redirections du wiki + nom de l'infobox
CREATE TABLE IF NOT EXISTS aliases (
    alias       TEXT NOT NULL,
    article_id  INTEGER NOT NULL REFERENCES articles(id),
    source      TEXT NOT NULL,              -- redirect | title | infobox
    PRIMARY KEY (alias, article_id)
);
CREATE INDEX IF NOT EXISTS idx_aliases_lower ON aliases(lower(alias));

-- Relations issues des champs d'infobox (homeworld, masters, affiliation…)
CREATE TABLE IF NOT EXISTS relations (
    src_id     INTEGER NOT NULL REFERENCES articles(id),
    field      TEXT NOT NULL,
    dst_title  TEXT NOT NULL,
    dst_id     INTEGER REFERENCES articles(id),
    ord        INTEGER NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_rel_src ON relations(src_id, field);
CREATE INDEX IF NOT EXISTS idx_rel_dst ON relations(dst_id, field);

-- Événements datés (pages d'année + dates d'infobox)
CREATE TABLE IF NOT EXISTS events (
    id          INTEGER PRIMARY KEY,
    kind        TEXT NOT NULL,              -- event | battle | birth | death | conflict
    title       TEXT NOT NULL,
    description TEXT,
    date_start  REAL NOT NULL,
    date_end    REAL NOT NULL,
    precision   TEXT NOT NULL,
    continuity  TEXT NOT NULL,
    article_id  INTEGER REFERENCES articles(id),  -- l'entité principale (bataille, personnage)
    place_id    INTEGER REFERENCES articles(id),
    source      TEXT NOT NULL,              -- year_page | infobox
    source_id   INTEGER REFERENCES articles(id),
    links       TEXT                        -- JSON [titres liés]
);
CREATE INDEX IF NOT EXISTS idx_events_date ON events(continuity, date_start);
CREATE INDEX IF NOT EXISTS idx_events_article ON events(article_id);

-- Lieux : position galactique
CREATE TABLE IF NOT EXISTS places (
    article_id  INTEGER PRIMARY KEY REFERENCES articles(id),
    region      TEXT,
    sector      TEXT,
    system      TEXT,
    grid        TEXT,                       -- 'R-16'
    grid_source TEXT                        -- self | system | sector
);

-- Passages de texte (pour la recherche, étape 4)
CREATE TABLE IF NOT EXISTS passages (
    id          INTEGER PRIMARY KEY,
    article_id  INTEGER NOT NULL REFERENCES articles(id),
    section     TEXT,
    ord         INTEGER,
    text        TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_passages_article ON passages(article_id);

-- Redirections brutes (résolues en alias en fin d'ingestion)
CREATE TABLE IF NOT EXISTS redirects (
    title   TEXT PRIMARY KEY,
    target  TEXT NOT NULL
);

-- Journal des valeurs non comprises (dates illisibles…)
CREATE TABLE IF NOT EXISTS ingest_log (
    kind     TEXT,
    title    TEXT,
    value    TEXT
);
"""

FTS = """
CREATE VIRTUAL TABLE IF NOT EXISTS passages_fts USING fts5(
    text, title, section, content='passages', content_rowid='id', tokenize='porter unicode61'
);
"""


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    con.row_factory = sqlite3.Row
    return con


def create(con: sqlite3.Connection) -> None:
    con.executescript(SCHEMA)
