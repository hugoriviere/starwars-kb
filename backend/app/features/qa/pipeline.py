"""Questions-réponses, version « pipeline fixe » (étape 5a).

1. Repérer les entités citées dans la question (table d'alias).
2. Contexte = fiches structurées de ces entités + passages trouvés par la recherche hybride.
3. Le LLM répond UNIQUEMENT à partir de ce contexte, en citant ses sources [n].

Choix délibéré : pas d'agent autonome ici. Un petit modèle local suit mieux un
pipeline fixe ; le mode agent (outils choisis par le LLM) viendra en 5b.
"""
from __future__ import annotations

import json
import re
import sqlite3
import time
from dataclasses import dataclass, field
from typing import Iterator

from app.kb.queries import wiki_url
from app.llm.provider import LLMProvider
from app.search.hybrid import STOPWORDS, search

MAX_ENTITIES = 3
MAX_PASSAGES = 5
PASSAGE_CHARS = 900   # le modèle local lit ~20-40 tokens/s sur CPU : un contexte court = une réponse rapide
SUMMARY_CHARS = 450
KEY_FIELDS = [
    "type", "homeworld", "birth", "death", "species", "gender", "affiliation", "masters", "apprentices",
    "parents", "children", "partners", "siblings", "region", "sector", "system", "coordinates", "capital",
    "conflict", "date", "place", "result", "side1", "side2", "commanders1", "commanders2", "leader",
    "founded", "dissolved", "manufacturer", "class", "climate", "terrain", "language", "designation",
]

SYSTEM = """You are a Star Wars lore expert answering questions for a fan.
Rules:
- Answer ONLY from the numbered sources in the context. Do not use outside knowledge.
- Cite the sources you use with their number in brackets, e.g. [1] or [2][4].
- If the sources do not contain the answer, say clearly that you could not find it in the knowledge base.
- Continuity in scope: {continuity}. Dates use BBY/ABY (before/after the Battle of Yavin).
- Be concise: 2 to 6 sentences unless the question asks for a list."""


@dataclass
class Source:
    n: int
    kind: str  # entity | passage
    article_id: int
    title: str
    section: str | None
    url: str
    text: str


@dataclass
class Prepared:
    question: str
    continuity: str
    entities: list[dict]
    sources: list[Source]
    prompt: str
    timings: dict = field(default_factory=dict)


def link_entities(con: sqlite3.Connection, question: str, continuity: str) -> list[dict]:
    """N-grammes de la question (du plus long au plus court) -> alias connus."""
    words = re.findall(r"[\w'-]+", question)
    cont_sql = "a.continuity = ?" if continuity in ("canon", "legends") else "a.continuity IN ('canon','legends')"
    params_c = [continuity] if continuity in ("canon", "legends") else []
    found: list[dict] = []
    used = [False] * len(words)
    for n in range(min(6, len(words)), 0, -1):
        for i in range(len(words) - n + 1):
            if any(used[i : i + n]):
                continue
            gram = " ".join(words[i : i + n])
            if n == 1 and (gram.lower() in STOPWORDS or len(gram) < 4 or gram.islower()):
                continue
            row = con.execute(
                f"""SELECT a.id, a.name, a.type, a.category, a.continuity FROM aliases al
                    JOIN articles a ON a.id = al.article_id
                    WHERE lower(al.alias) = lower(?) AND {cont_sql}
                    ORDER BY (al.source = 'title') DESC, a.n_chars DESC LIMIT 1""",
                [gram] + params_c,
            ).fetchone()
            if row and all(f["id"] != row["id"] for f in found):
                found.append(dict(row))
                for j in range(i, i + n):
                    used[j] = True
            if len(found) >= MAX_ENTITIES:
                return found
    return found


def entity_card(con: sqlite3.Connection, article_id: int) -> str:
    a = con.execute("SELECT name, type, continuity, summary, attrs FROM articles WHERE id=?", (article_id,)).fetchone()
    attrs = json.loads(a["attrs"] or "{}")
    lines = [f"{a['name']} ({a['type'] or 'article'}, {a['continuity']})", a["summary"][:SUMMARY_CHARS]]
    for k in KEY_FIELDS:
        if k in attrs:
            lines.append(f"- {k}: {'; '.join(attrs[k][:6])[:220]}")
    evs = con.execute(
        "SELECT kind, title, date_start, date_end, precision FROM events WHERE article_id=? ORDER BY date_start LIMIT 8",
        (article_id,),
    ).fetchall()
    for e in evs:
        y = e["date_start"]
        lines.append(f"- dated {e['kind']}: {e['title']} ({abs(y):g} {'BBY' if y < 0 else 'ABY'})")
    return "\n".join(lines)


def prepare(con: sqlite3.Connection, question: str, continuity: str = "canon") -> Prepared:
    t0 = time.perf_counter()
    entities = link_entities(con, question, continuity)
    sources: list[Source] = []
    for e in entities:
        title = con.execute("SELECT title FROM articles WHERE id=?", (e["id"],)).fetchone()[0]
        sources.append(Source(len(sources) + 1, "entity", e["id"], e["name"], None, wiki_url(title),
                              entity_card(con, e["id"])))
    t1 = time.perf_counter()
    for h in search(con, question, continuity, k=MAX_PASSAGES):
        title = con.execute("SELECT title FROM articles WHERE id=?", (h.article_id,)).fetchone()[0]
        sources.append(Source(len(sources) + 1, "passage", h.article_id, h.title, h.section, wiki_url(title),
                              h.text[:PASSAGE_CHARS]))
    t2 = time.perf_counter()
    ctx = "\n\n".join(
        f"[{s.n}] {s.title}{' — ' + s.section if s.section and s.section != 'Introduction' else ''}"
        f"{' (structured record)' if s.kind == 'entity' else ''}\n{s.text}"
        for s in sources
    )
    prompt = f"<context>\n{ctx}\n</context>\n\nQuestion: {question}"
    return Prepared(question, continuity, entities, sources, prompt,
                    {"link_s": round(t1 - t0, 2), "search_s": round(t2 - t1, 2)})


def answer(con: sqlite3.Connection, llm: LLMProvider, question: str, continuity: str = "canon") -> dict:
    p = prepare(con, question, continuity)
    t0 = time.perf_counter()
    r = llm.chat([{"role": "user", "content": p.prompt}], system=SYSTEM.format(continuity=continuity), max_tokens=600)
    p.timings["llm_s"] = round(time.perf_counter() - t0, 1)
    return {
        "question": question,
        "answer": r.text.strip(),
        "entities": p.entities,
        "sources": [s.__dict__ for s in p.sources],
        "timings": p.timings,
        "tokens": {"input": r.input_tokens, "output": r.output_tokens},
    }


def answer_stream(con: sqlite3.Connection, llm: LLMProvider, question: str, continuity: str = "canon") -> Iterator[dict]:
    """Version streaming : d'abord les sources, puis le texte au fil de l'eau."""
    p = prepare(con, question, continuity)
    yield {"type": "sources", "entities": p.entities, "sources": [s.__dict__ for s in p.sources], "timings": p.timings}
    for piece in llm.stream([{"role": "user", "content": p.prompt}], system=SYSTEM.format(continuity=continuity), max_tokens=600):
        yield {"type": "delta", "text": piece}
    yield {"type": "done"}
