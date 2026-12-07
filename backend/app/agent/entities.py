"""Lectures sur la base de connaissances utilisées par les outils de l'agent et par les règles métier."""
from __future__ import annotations

import json
import re
import sqlite3

# relations « personnelles » de l'infobox exposées à l'agent (champ KB -> sens)
KB_REL_FIELDS = ("parents", "children", "siblings", "partners", "masters", "apprentices")
TITLE_WORDS = {
    "darth", "count", "general", "admiral", "grand", "captain", "master", "jedi", "lord", "emperor", "queen",
    "king", "senator", "supreme", "leader", "moff", "commander", "princess", "prince", "doctor", "the", "of",
    "lady", "sir", "baron", "chancellor", "governor", "director", "agent", "major", "colonel", "lieutenant",
}


def fmt_year(y: float | None) -> str | None:
    if y is None:
        return None
    return f"{abs(y):g} {'BBY' if y < 0 else 'ABY'}"


def parse_year(s: str | float | int | None) -> float | None:
    """'19 BBY' -> -19 ; '4 ABY' -> 4 ; -19 -> -19. None si illisible."""
    if s is None or s == "":
        return None
    if isinstance(s, (int, float)):
        return float(s)
    m = re.fullmatch(r"\s*(-?\d+(?:\.\d+)?)\s*(BBY|ABY)?\s*", str(s), re.I)
    if not m:
        raise ValueError(f"unreadable date {s!r}: use a year like '19 BBY' or '4 ABY'")
    y = float(m.group(1))
    if m.group(2) and m.group(2).upper() == "BBY":
        y = -abs(y)
    return y


def get(con: sqlite3.Connection, article_id: int) -> sqlite3.Row | None:
    return con.execute(
        "SELECT id, title, name, continuity, type, category, summary, attrs FROM articles WHERE id=?", (article_id,)
    ).fetchone()


def lifespan(con: sqlite3.Connection, article_id: int) -> tuple[float | None, float | None]:
    born = died = None
    for kind, y in con.execute(
        "SELECT kind, min(date_start) FROM events WHERE article_id=? AND kind IN ('birth','death') GROUP BY kind",
        (article_id,),
    ):
        if kind == "birth":
            born = y
        else:
            died = y
    return born, died


def find(con: sqlite3.Connection, name: str, continuity: str = "canon", limit: int = 5) -> list[dict]:
    """Candidats pour un nom : alias exacts d'abord, puis noms contenant la chaîne.
    Plusieurs candidats = nom ambigu : c'est à l'agent (ou à l'utilisateur) de choisir."""
    name = name.strip()
    seen: dict[int, dict] = {}
    rows = con.execute(
        """SELECT a.id, a.name, a.type, a.category, a.n_chars, al.source FROM aliases al
           JOIN articles a ON a.id = al.article_id
           WHERE lower(al.alias) = lower(?) AND a.continuity = ?
           ORDER BY (al.source = 'title') DESC, a.n_chars DESC LIMIT 10""",
        (name, continuity),
    ).fetchall()
    if len(rows) < limit and len(name) >= 3:
        rows += con.execute(
            """SELECT id, name, type, category, n_chars, 'partial' FROM articles
               WHERE continuity = ? AND name LIKE ? AND category IS NOT NULL
               ORDER BY n_chars DESC LIMIT 10""",
            (continuity, f"%{name}%"),
        ).fetchall()
    for r in rows:
        if r[0] in seen or len(seen) >= limit:
            continue
        born, died = lifespan(con, r[0])
        a = get(con, r[0])
        seen[r[0]] = {
            "entity_id": r[0], "name": r[1], "type": r[2], "category": r[3],
            "born": fmt_year(born), "died": fmt_year(died),
            "summary": (a["summary"] or "")[:160],
            "match": "exact" if r[5] != "partial" else "partial",
        }
    return list(seen.values())


def names_for(con: sqlite3.Connection, article_id: int) -> list[str]:
    """Façons dont un passage peut nommer l'entité (nom, alias, prénom/nom isolés)."""
    a = get(con, article_id)
    if not a:
        return []
    out = {a["name"].lower()}
    for (al,) in con.execute(
        "SELECT alias FROM aliases WHERE article_id=? AND length(alias) >= 4 LIMIT 60", (article_id,)
    ):
        out.add(al.lower().split("/")[0].strip())
    for tok in re.findall(r"[\w'-]+", a["name"]):
        if len(tok) >= 4 and tok.lower() not in TITLE_WORDS:
            out.add(tok.lower())
    return sorted(out, key=len, reverse=True)


def mentions(con: sqlite3.Connection, text: str, article_id: int) -> bool:
    t = text.lower()
    return any(re.search(r"(?<![\w])" + re.escape(n) + r"(?![\w])", t) for n in names_for(con, article_id))


def kb_relations(con: sqlite3.Connection, article_id: int) -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    for field, dst_title, dst_id in con.execute(
        f"""SELECT field, dst_title, dst_id FROM relations WHERE src_id=? AND field IN ({','.join('?' * len(KB_REL_FIELDS))})
            ORDER BY field, ord""",
        (article_id, *KB_REL_FIELDS),
    ):
        item = {"entity_id": dst_id, "name": dst_title.split("/")[0]}
        if dst_id:
            d = get(con, dst_id)
            if d:
                item["name"] = d["name"]
                b, de = lifespan(con, dst_id)
                item["born"], item["died"] = fmt_year(b), fmt_year(de)
        out.setdefault(field, []).append(item)
    return out


def card(con: sqlite3.Connection, article_id: int) -> dict | None:
    a = get(con, article_id)
    if not a:
        return None
    attrs = json.loads(a["attrs"] or "{}")
    born, died = lifespan(con, article_id)
    keep = ("species", "homeworld", "gender", "affiliation", "type")
    return {
        "entity_id": a["id"], "name": a["name"], "type": a["type"], "continuity": a["continuity"],
        "born": fmt_year(born), "died": fmt_year(died),
        "summary": (a["summary"] or "")[:500],
        **{k: attrs[k][:6] for k in keep if k in attrs},
        "relations": kb_relations(con, article_id),
    }
