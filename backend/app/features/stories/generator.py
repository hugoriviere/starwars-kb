"""Générateur de courtes histoires fidèles au lore (étape 6).

1. Contraintes tirées de la base : fiches des personnages et du lieu, qui est vivant
   à la date choisie, ce qui se passe dans la galaxie autour de cette date.
2. Plan en 3 actes (court, montré à l'utilisateur).
3. Rédaction au ton des films, en streaming.
4. Vérification de cohérence déterministe : personnages cités déjà morts / pas encore nés.
"""
from __future__ import annotations

import re
import sqlite3
from dataclasses import dataclass, field
from typing import Iterator

from app.features.qa.pipeline import entity_card
from app.llm.provider import LLMProvider

LENGTHS = {"short": (350, 700), "medium": (700, 1300)}  # (mots visés, max_tokens)

STYLE = """Write in the tone of the Star Wars films:
- mythic and earnest, a clear struggle between light and darkness, with hope at its heart;
- vivid, economical action; short scenes that cut quickly;
- snappy dialogue that reveals character; a touch of humor (droids, scoundrels);
- concrete sensory details of the setting: ships, droids, creatures, alien worlds;
- third person, past tense.
Structure the story in three acts (call to adventure / confrontation / resolution), in about {words} words.
The story must be ORIGINAL: do not retell scenes from the films or shows."""

SYSTEM = """You are a writer of short Star Wars stories that stay faithful to established lore ({continuity}).
Respect the FACTS block strictly: who is alive at that date, where places are, who belongs to which faction.
Never contradict a fact; if unsure about a detail, leave it vague rather than inventing a precise fact."""


@dataclass
class StoryRequest:
    year: float
    character_ids: list[int] = field(default_factory=list)
    place_id: int | None = None
    idea: str = ""
    tone: str = "adventure"
    length: str = "short"
    continuity: str = "canon"


def _year(y: float) -> str:
    return f"{abs(y):g} {'BBY' if y < 0 else 'ABY'}"


def life_span(con: sqlite3.Connection, article_id: int) -> tuple[float | None, float | None]:
    rows = con.execute(
        "SELECT kind, date_start, date_end FROM events WHERE article_id=? AND kind IN ('birth','death')", (article_id,)
    ).fetchall()
    birth = next((r["date_start"] for r in rows if r["kind"] == "birth"), None)
    death = next((r["date_end"] for r in rows if r["kind"] == "death"), None)
    return birth, death


def facts_block(con: sqlite3.Connection, req: StoryRequest) -> tuple[str, list[str]]:
    lines, warnings = [f"Story date: {_year(req.year)}."], []
    for cid in req.character_ids:
        name = con.execute("SELECT name FROM articles WHERE id=?", (cid,)).fetchone()
        if not name:
            continue
        birth, death = life_span(con, cid)
        status = ""
        if death is not None and req.year > death:
            status = f"DEAD since {_year(death)} — may only appear as a memory, a legend or a Force spirit."
            warnings.append(f"{name[0]} died in {_year(death)}, before the story date.")
        elif birth is not None and req.year < birth:
            status = f"NOT YET BORN (born {_year(birth)}) — must not appear."
            warnings.append(f"{name[0]} is not born yet at that date ({_year(birth)}).")
        elif birth is not None:
            status = f"about {req.year - birth:g} years old at that date."
        lines.append(f"\nCHARACTER: {entity_card(con, cid)}\nStatus at story date: {status or 'alive (dates unknown)'}")
    if req.place_id:
        lines.append(f"\nSETTING: {entity_card(con, req.place_id)}")
    cont_sql = "continuity = ?" if req.continuity in ("canon", "legends") else "continuity IN ('canon','legends')"
    params = [req.continuity] if req.continuity in ("canon", "legends") else []
    around = con.execute(
        f"""SELECT kind, title, date_start FROM events
            WHERE {cont_sql} AND date_start BETWEEN ? AND ? AND kind IN ('conflict','battle','event')
            ORDER BY abs(date_start - ?), (kind = 'conflict') DESC LIMIT 10""",
        params + [req.year - 2, req.year + 1, req.year],
    ).fetchall()
    if around:
        lines.append("\nGALAXY AROUND THAT DATE:")
        lines += [f"- {_year(e['date_start'])}: {e['title']}" for e in around]
    return "\n".join(lines), warnings


def outline_prompt(facts: str, req: StoryRequest) -> str:
    return (
        f"<facts>\n{facts}\n</facts>\n\nIdea from the reader: {req.idea or '(free)'}\nTone: {req.tone}\n\n"
        "Write a 3-act outline for an ORIGINAL short story: exactly three lines starting with "
        "'Act I:', 'Act II:', 'Act III:', one sentence each. No other text."
    )


def story_prompt(facts: str, outline: str, req: StoryRequest) -> str:
    words = LENGTHS.get(req.length, LENGTHS["short"])[0]
    return (
        f"<facts>\n{facts}\n</facts>\n\n<outline>\n{outline}\n</outline>\n\n"
        f"{STYLE.format(words=words)}\nTone: {req.tone}. Reader's idea: {req.idea or '(free)'}\n\n"
        "Start with a title on its own line, then the story."
    )


def check_story(con: sqlite3.Connection, text: str, year: float, continuity: str) -> list[str]:
    """Signale les personnages mentionnés qui sont morts / pas nés à la date de l'histoire."""
    cont_sql = "a.continuity = ?" if continuity in ("canon", "legends") else "a.continuity IN ('canon','legends')"
    params = [continuity] if continuity in ("canon", "legends") else []
    names = set(re.findall(r"\b[A-Z][\w'-]+(?:\s+[A-Z][\w'-]+){0,2}\b", text))
    issues, seen = [], set()
    for n in sorted(names, key=len, reverse=True):
        row = con.execute(
            f"""SELECT a.id, a.name FROM aliases al JOIN articles a ON a.id = al.article_id
                WHERE lower(al.alias) = lower(?) AND a.category = 'character' AND {cont_sql}
                ORDER BY a.n_chars DESC LIMIT 1""",
            [n] + params,
        ).fetchone()
        if not row or row["id"] in seen:
            continue
        seen.add(row["id"])
        birth, death = life_span(con, row["id"])
        if death is not None and year > death + 0.5:
            issues.append(f"{row['name']} appears but died in {_year(death)} (story set in {_year(year)}).")
        elif birth is not None and year < birth - 0.5:
            issues.append(f"{row['name']} appears but is only born in {_year(birth)} (story set in {_year(year)}).")
    return issues


def generate_stream(con: sqlite3.Connection, llm: LLMProvider, req: StoryRequest) -> Iterator[dict]:
    facts, warnings = facts_block(con, req)
    yield {"type": "facts", "facts": facts, "warnings": warnings}
    system = SYSTEM.format(continuity=req.continuity)
    outline = llm.chat([{"role": "user", "content": outline_prompt(facts, req)}], system=system, max_tokens=250).text.strip()
    yield {"type": "outline", "outline": outline}
    max_tokens = LENGTHS.get(req.length, LENGTHS["short"])[1] * 2
    story = ""
    for piece in llm.stream([{"role": "user", "content": story_prompt(facts, outline, req)}], system=system, max_tokens=max_tokens):
        story += piece
        yield {"type": "delta", "text": piece}
    yield {"type": "check", "issues": check_story(con, story, req.year, req.continuity)}
    yield {"type": "done"}
