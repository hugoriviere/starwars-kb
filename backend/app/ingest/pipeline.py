"""Pipeline d'ingestion : dump XML Wookieepedia -> base SQLite.

    python -m app.ingest.pipeline [--limit N] [--no-text]

Passe 1 (flux sur le dump) : articles, infobox, alias, relations brutes, lieux,
         passages de texte, puces des pages d'année.
Passe 2 (SQL) : résolution des liens -> ids, événements, propagation des
         coordonnées de grille (planète <- système <- secteur), index plein texte.
La base est reconstruite de zéro à chaque exécution (idempotent).
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import time
from collections import Counter

from app import config
from app.ingest import enrich
from app.ingest import wikitext as wt
from app.ingest.dates import parse_date, year_page
from app.ingest.dump import iter_pages
from app.kb.schema import FTS, connect, create

# Template d'infobox -> catégorie affichée. Les types inconnus restent 'other'.
CATEGORIES = {
    "character": {"Character", "Droid", "Person_infobox"},
    "place": {
        "CelestialBody", "System", "Sector", "Region", "Star", "City", "TerrestrialRegion",
        "Structure", "Nebula", "SpaceStation", "Location", "Cluster", "Asteroid", "Moon",
        "TerrestrialLocation", "StarCluster", "GalacticLocation", "Galaxy",
    },
    "event": {"Battle", "War", "Event", "Mission", "Duel", "Treaty", "Election", "Disaster", "Campaign"},
    "organization": {"Organization", "Company", "Government", "MilitaryUnit", "Fleet", "Religion", "Family", "Band"},
    "species": {"Species", "Creature"},
    "vehicle": {
        "StarshipClass", "IndividualShip", "RepulsorliftVehicle", "GroundVehicle", "AquaticVehicle",
        "WalkerClass", "SpaceStationClass", "DroidSeries", "StarshipSeries",
    },
    "item": {"Weapon", "Device", "Lightsaber", "Armor", "Clothing", "Substance", "Food", "Holocron"},
    "trade_route": {"TradeRoute"},
    "year": {"Year"},
    "media": {"Book", "Film", "ComicBook", "MagazineIssue", "ReferenceBook", "BookSeries", "TelevisionEpisode", "VideoGame", "Person"},
}
TYPE_TO_CATEGORY = {t: c for c, ts in CATEGORIES.items() for t in ts}

# Bandeaux de tête qui ne sont pas des infobox
BANNERS = {"Top", "MultipleIssues", "Quote", "Conflicting", "Youmay", "Otheruses", "Update", "Citation",
           "ScrollBox", "Cleanup", "Image", "Interlang", "Redlink", "TCWRetcon", "Dablink", "For",
           "RelatedCategories"}

# Champs d'infobox conservés comme relations
RELATION_FIELDS = {
    "homeworld", "species", "affiliation", "masters", "apprentices", "parents", "children",
    "partners", "siblings", "families", "region", "sector", "system", "suns", "moons", "routes",
    "conflict", "place", "side1", "side2", "side3", "commanders1", "commanders2", "commanders3",
    "capital", "leader", "headquarters", "founder", "manufacturer", "affiliations", "otherobjects",
    "endpoints", "junctions", "regions", "sectors", "prev", "next", "native", "major cities",
    "locations",
}
DATE_FIELDS = {"birth", "death", "date", "founded", "dissolved", "begins", "ends", "constructed", "destroyed"}

TOP_INFOBOX_RE = re.compile(r"\{\{\s*([A-Za-z][\w ]*?)\s*\n\s*\|")
GRID_RE = re.compile(r"\b([A-Z])-?(\d{1,2})\b")
PASSAGE_CHARS = 1800  # ~400 tokens


def find_infobox(text: str) -> tuple[str, dict[str, str]] | None:
    """Premier template multi-lignes de tête qui n'est pas un bandeau."""
    for m in TOP_INFOBOX_RE.finditer(text[:40000]):
        name = m.group(1).strip()
        if name in BANNERS:
            continue
        end = wt.matching_braces(text, m.start())
        if end is None:
            return None
        return name, wt.split_params(text[m.start() + 2 : end - 2])
    return None


def chunk_sections(sections: list[tuple[str, str]]) -> list[tuple[str, str]]:
    """Découpe en passages ~PASSAGE_CHARS sur les frontières de paragraphes."""
    out: list[tuple[str, str]] = []
    for title, text in sections:
        buf = ""
        for para in text.split("\n"):
            para = para.strip()
            if not para:
                continue
            if buf and len(buf) + len(para) > PASSAGE_CHARS:
                out.append((title, buf))
                buf = ""
            if len(para) > PASSAGE_CHARS * 1.5:  # paragraphe géant : coupe aux phrases
                for sent in re.split(r"(?<=[.!?])\s+", para):
                    if buf and len(buf) + len(sent) > PASSAGE_CHARS:
                        out.append((title, buf))
                        buf = ""
                    buf += (" " if buf else "") + sent
            else:
                buf += ("\n" if buf else "") + para
        if buf:
            out.append((title, buf))
    return out


def first_sentence(text: str, limit: int = 140) -> str:
    s = re.split(r"(?<=[.!?])\s", text, maxsplit=1)[0]
    return s if len(s) <= limit else s[: limit - 1].rsplit(" ", 1)[0] + "…"


# --- Passe 1 ------------------------------------------------------------------


def pass1(con: sqlite3.Connection, limit: int | None, with_text: bool) -> Counter:
    stats: Counter = Counter()
    year_rows: list[tuple] = []
    t0 = time.perf_counter()
    cur = con.cursor()
    for i, page in enumerate(iter_pages(config.DUMP_XML, namespaces={0})):
        if limit and i >= limit:
            break
        if page.redirect:
            cur.execute("INSERT OR IGNORE INTO redirects VALUES (?, ?)", (page.title, page.redirect))
            stats["redirects"] += 1
            continue
        if re.search(r"\{\{\s*(Disambig|Disambiguation)\b", page.text[:3000]) or page.title.endswith("(disambiguation)"):
            stats["disambiguations_skipped"] += 1
            continue
        flags = wt.top_flags(page.text)
        cont = wt.continuity(page.title, flags)
        name = wt.display_title(page.title)
        box = find_infobox(page.text)
        itype, params = (box if box else (None, {}))
        category = TYPE_TO_CATEGORY.get(itype or "", "other")
        if cont == "real":
            category = "media" if category == "other" else category

        attrs: dict[str, list[str]] = {}
        for k, v in params.items():
            if k in {"image", "imagebg"} or not v.strip():
                continue
            vals = wt.list_values(v)
            if vals:
                attrs[k] = vals
        sections = wt.article_sections(page.text)  # aussi nécessaire pour le résumé
        summary = sections[0][1].split("\n")[0][:1000] if sections else ""
        eras = [wt.ERA_FLAGS[f] for f in flags if f in wt.ERA_FLAGS]
        cur.execute(
            "INSERT INTO articles (id, title, name, continuity, type, category, eras, summary, attrs, n_chars)"
            " VALUES (?,?,?,?,?,?,?,?,?,?)",
            (page.page_id, page.title, name, cont, itype, category, json.dumps(eras),
             summary, json.dumps(attrs, ensure_ascii=False), len(page.text)),
        )
        cur.execute("INSERT OR IGNORE INTO aliases VALUES (?,?,?)", (name, page.page_id, "title"))
        if "name" in attrs:
            for n in re.split(r"\s{2,}|<br\s*/?>", params["name"]):
                n = wt.to_text(n)
                if n and n != name and len(n) < 80:
                    cur.execute("INSERT OR IGNORE INTO aliases VALUES (?,?,?)", (n, page.page_id, "infobox"))

        # relations brutes (cibles résolues en passe 2)
        for field, raw in params.items():
            if field in RELATION_FIELDS:
                for ordn, target in enumerate(wt.link_targets(raw)):
                    cur.execute("INSERT INTO relations (src_id, field, dst_title, ord) VALUES (?,?,?,?)",
                                (page.page_id, field, target, ordn))

        # lieux
        if category == "place" or "coordinates" in params:
            grid = None
            coord = wt.to_text(params.get("coordinates", ""))
            gm = GRID_RE.search(coord)
            if gm:
                grid = f"{gm.group(1)}-{int(gm.group(2))}"
            first = lambda f: (wt.link_targets(params.get(f, "")) or [None])[0]  # noqa: E731
            cur.execute("INSERT OR REPLACE INTO places VALUES (?,?,?,?,?,?)",
                        (page.page_id, first("region"), first("sector"), first("system"), grid,
                         "self" if grid else None))
            stats["places"] += 1

        # dates d'infobox -> journal des valeurs illisibles (les événements sont créés en passe 2)
        for field in DATE_FIELDS & params.keys():
            raw = params[field]
            if raw.strip() and parse_date(raw) is None and re.search(r"BBY|ABY", raw):
                cur.execute("INSERT INTO ingest_log VALUES (?,?,?)", (f"date:{field}", page.title, raw[:300]))

        # pages d'année : puces des sections
        y = year_page(page.title)
        if y is not None:
            for section, kind in (("Events", "event"), ("Battles", "battle"), ("Births", "birth"), ("Deaths", "death")):
                raw = wt.section_raw(page.text, section)
                for b in wt.bullets(raw) if raw else []:
                    year_rows.append((kind, b, y, cont, page.page_id))
            stats["year_pages"] += 1

        if with_text and cont != "real":
            for ordn, (sec, txt) in enumerate(chunk_sections(sections)):
                cur.execute("INSERT INTO passages (article_id, section, ord, text) VALUES (?,?,?,?)",
                            (page.page_id, sec, ordn, txt))
                stats["passages"] += 1

        stats["articles"] += 1
        stats[f"cont:{cont}"] += 1
        if stats["articles"] % 20000 == 0:
            con.commit()
            print(f"  {stats['articles']:>7} articles  {time.perf_counter() - t0:6.0f}s", flush=True)

    con.execute("CREATE TABLE IF NOT EXISTS year_bullets (kind TEXT, raw TEXT, year REAL, continuity TEXT, source_id INTEGER)")
    con.executemany("INSERT INTO year_bullets VALUES (?,?,?,?,?)", year_rows)
    con.commit()
    stats["seconds_pass1"] = int(time.perf_counter() - t0)
    return stats


# --- Passe 2 ------------------------------------------------------------------


class Resolver:
    """Titre de lien -> id d'article (suit les redirections, tolère la casse)."""

    def __init__(self, con: sqlite3.Connection):
        self.by_title = {r[0]: r[1] for r in con.execute("SELECT title, id FROM articles")}
        self.lower = {}
        for t, i in self.by_title.items():
            self.lower.setdefault(t.lower(), i)
        self.redirects = {r[0]: r[1] for r in con.execute("SELECT title, target FROM redirects")}

    def __call__(self, title: str | None) -> int | None:
        if not title:
            return None
        for _ in range(3):
            if title in self.by_title:
                return self.by_title[title]
            if title in self.redirects:
                title = self.redirects[title].split("#")[0]
                continue
            break
        return self.lower.get(title.lower())


def pass2(con: sqlite3.Connection, stats: Counter) -> None:
    t0 = time.perf_counter()
    resolve = Resolver(con)

    # alias depuis les redirections
    rows = [(alias, resolve(alias)) for alias in resolve.redirects]
    con.executemany("INSERT OR IGNORE INTO aliases VALUES (?,?, 'redirect')",
                    [(wt.display_title(a), i) for a, i in rows if i])

    # relations : dst_id
    rel = con.execute("SELECT rowid, dst_title FROM relations").fetchall()
    con.executemany("UPDATE relations SET dst_id=? WHERE rowid=?",
                    [(resolve(t), rid) for rid, t in rel])

    # propagation de la grille : planète <- système <- secteur
    places = {r["article_id"]: dict(r) for r in con.execute("SELECT * FROM places")}
    for src in ("system", "sector"):
        for pid, p in places.items():
            if p["grid"] or not p[src]:
                continue
            other = places.get(resolve(p[src]))
            if other and other["grid"]:
                p["grid"], p["grid_source"] = other["grid"], src
                con.execute("UPDATE places SET grid=?, grid_source=? WHERE article_id=?", (p["grid"], src, pid))

    # événements depuis les pages d'année
    events: list[tuple] = []
    seen: set[tuple] = set()  # (kind, article_id) déjà daté
    for kind, raw, year, cont, src in con.execute("SELECT * FROM year_bullets"):
        links = wt.link_targets(raw)
        text = wt.to_text(raw)
        if not text:
            continue
        article_id = None
        if kind in ("battle", "birth", "death") and links:
            article_id = resolve(links[0])
        if kind == "battle" and article_id:
            title = wt.display_title(con.execute("SELECT title FROM articles WHERE id=?", (article_id,)).fetchone()[0])
        elif kind in ("birth", "death") and article_id:
            who = con.execute("SELECT name FROM articles WHERE id=?", (article_id,)).fetchone()[0]
            title = f"{'Birth' if kind == 'birth' else 'Death'} of {who}"
        else:
            title = first_sentence(text)
        if article_id:
            seen.add((kind, article_id))
        events.append((kind, title, text, year, year, "exact", cont, article_id, None,
                       "year_page", src, json.dumps(links, ensure_ascii=False)))

    # Fait définitionnel : la bataille de Yavin EST l'an 0 du calendrier BBY/ABY.
    # L'infobox Canon ne porte pas de date (c'est l'origine du calendrier), donc on l'ajoute.
    for title in ("Battle of Yavin", "Battle of Yavin/Legends"):
        r = con.execute("SELECT id, name, continuity FROM articles WHERE title=?", (title,)).fetchone()
        if r and ("battle", r["id"]) not in seen:
            seen.add(("battle", r["id"]))
            events.append(("battle", r["name"], "Destruction of the first Death Star; year 0 of the BBY/ABY calendar.",
                           0.0, 0.0, "exact", r["continuity"], r["id"], None, "definition", r["id"], "[]"))

    # événements depuis les dates d'infobox (seulement si pas déjà datés par une page d'année)
    for row in con.execute(
        "SELECT id, name, continuity, category, type, attrs FROM articles WHERE category IN ('event','character')"
    ):
        attrs = json.loads(row["attrs"])
        raw_box = None
        if row["category"] == "event":
            fields = [("date", "battle" if row["type"] == "Battle" else ("conflict" if row["type"] == "War" else "event"))]
        else:
            fields = [("birth", "birth"), ("death", "death")]
        for field, kind in fields:
            if field not in attrs:
                continue
            raw_box = " ".join(attrs[field])
            d = parse_date(raw_box)
            if not d:
                continue
            key = (kind, row["id"])
            if key in seen or (kind in ("event", "conflict") and ("battle", row["id"]) in seen):
                continue
            seen.add(key)
            title = row["name"] if kind in ("battle", "event", "conflict") else \
                f"{'Birth' if kind == 'birth' else 'Death'} of {row['name']}"
            events.append((kind, title, None, d.start, d.end, d.precision, row["continuity"], row["id"],
                           None, "infobox", row["id"], "[]"))

    con.executemany(
        "INSERT INTO events (kind, title, description, date_start, date_end, precision, continuity,"
        " article_id, place_id, source, source_id, links) VALUES (?,?,?,?,?,?,?,?,?,?,?,?)",
        events,
    )
    # lieu de l'événement : champ 'place' de l'infobox de l'article
    con.execute("""
        UPDATE events SET place_id = (
            SELECT r.dst_id FROM relations r
            WHERE r.src_id = events.article_id AND r.field = 'place' AND r.dst_id IS NOT NULL
            ORDER BY r.ord LIMIT 1)
        WHERE article_id IS NOT NULL""")
    stats["events"] = len(events)

    # index plein texte
    con.executescript(FTS)
    con.execute("""INSERT INTO passages_fts(rowid, text, title, section)
                   SELECT p.id, p.text, a.name, p.section FROM passages p JOIN articles a ON a.id = p.article_id""")
    con.commit()
    stats["seconds_pass2"] = int(time.perf_counter() - t0)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=None, help="nombre max de pages (test rapide)")
    ap.add_argument("--no-text", action="store_true", help="ne pas extraire les passages de texte")
    ap.add_argument("--db", default=str(config.DB_PATH))
    args = ap.parse_args()

    from pathlib import Path
    db = Path(args.db)
    tmp = db.with_suffix(".building.sqlite")
    for p in (tmp, Path(str(tmp) + "-wal"), Path(str(tmp) + "-shm")):
        p.unlink(missing_ok=True)
    con = connect(tmp)
    create(con)
    stats = pass1(con, args.limit, not args.no_text)
    pass2(con, stats)
    stats.update(enrich.run(con))
    con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
    con.close()
    for p in (db, Path(str(db) + "-wal"), Path(str(db) + "-shm")):
        p.unlink(missing_ok=True)
    tmp.replace(db)
    print(json.dumps(dict(stats), indent=1))


if __name__ == "__main__":
    main()
