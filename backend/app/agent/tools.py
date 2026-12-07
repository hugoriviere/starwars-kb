"""Outils de l'agent : schémas JSON (format « function calling ») + implémentations.

Classement par effet :
    READ   find_entity, get_entity, get_relations, find_path, search_passages, list_notebook
           -> exécutés directement.
    WRITE  add_relation, remove_relation
           -> validés par les règles métier (rules.py), puis mis EN ATTENTE de confirmation
              de l'utilisateur ; jamais exécutés par le modèle seul.

Chaque passage ou fiche renvoyé reçoit un numéro de source [n] global à l'exécution :
c'est ce numéro que le modèle cite dans sa réponse.
"""
from __future__ import annotations

import sqlite3
from collections import deque
from dataclasses import dataclass, field

from app.agent import entities, notebook, rules
from app.kb.queries import wiki_url
from app.search.retrievers import retrieve

READ, WRITE = "read", "write"
PASSAGE_CHARS = 700


def _fn(name: str, description: str, properties: dict, required: list[str]) -> dict:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {"type": "object", "properties": properties, "required": required},
        },
    }


SCHEMAS = [
    _fn("find_entity", "Find Star Wars entities (characters, places, organizations…) by name. Returns candidates "
        "with their entity_id. Several candidates means the name is ambiguous.",
        {"name": {"type": "string", "description": "Name or partial name, e.g. 'Kanan Jarrus'"}}, ["name"]),
    _fn("get_entity", "Structured record of an entity: summary, birth/death years, species, homeworld, affiliations "
        "and family/master relations from the knowledge base.",
        {"entity_id": {"type": "integer"}}, ["entity_id"]),
    _fn("get_relations", "Family and master/apprentice relations of an entity (parents, children, siblings, partners, "
        "masters, apprentices). With at_date, tells which relatives were alive at that date.",
        {"entity_id": {"type": "integer"},
         "relation": {"type": "string", "enum": list(entities.KB_REL_FIELDS), "description": "optional filter"},
         "at_date": {"type": "string", "description": "optional year like '19 BBY' or '4 ABY'"}},
        ["entity_id"]),
    _fn("find_path", "Shortest chain of family/master relations linking two entities (max 4 links).",
        {"from_id": {"type": "integer"}, "to_id": {"type": "integer"}}, ["from_id", "to_id"]),
    _fn("search_passages", "Search the Wookieepedia text for passages relevant to a query. Returns numbered sources "
        "[n] with their passage_id. Use it to answer questions and to find a source before recording a relation.",
        {"query": {"type": "string"}}, ["query"]),
    _fn("list_notebook", "List the entries currently in the user's relation notebook.", {}, []),
    _fn("add_relation", "WRITE ACTION (needs user confirmation). Record a relation in the user's notebook. "
        "Business rules are checked: entities exist, cited passage names both, both alive at at_date, "
        "a parent is born before the child, no duplicate.",
        {"relation": {"type": "string", "enum": list(rules.RELATIONS)},
         "src_id": {"type": "integer"}, "dst_id": {"type": "integer"},
         "source_passage_id": {"type": "integer", "description": "passage_id from search_passages supporting it"},
         "at_date": {"type": "string", "description": "optional year like '0 BBY'"},
         "note": {"type": "string"}},
        ["relation", "src_id", "dst_id", "source_passage_id"]),
    _fn("remove_relation", "WRITE ACTION (needs user confirmation). Delete an entry from the user's notebook.",
        {"entry_id": {"type": "integer"}}, ["entry_id"]),
]
EFFECT = {s["function"]["name"]: READ for s in SCHEMAS} | {"add_relation": WRITE, "remove_relation": WRITE}


@dataclass
class ToolContext:
    con: sqlite3.Connection           # base de connaissances (lecture seule)
    nb: sqlite3.Connection            # carnet (écriture)
    notebook_id: str
    retrieval_mode: str = "dense"     # dense (niveau 2) | hybrid_rerank (niveau 3)
    continuity: str = "canon"
    sources: list[dict] = field(default_factory=list)   # sources numérotées [n] vues pendant l'exécution
    retrieved: list[list[int]] = field(default_factory=list)  # passage_ids de chaque search_passages (pour Recall@k)

    def cite(self, kind: str, article_id: int, title: str, text: str, section: str | None = None,
             passage_id: int | None = None) -> int:
        for s in self.sources:
            if s["kind"] == kind and s["article_id"] == article_id and s.get("passage_id") == passage_id:
                # même entité vue par un autre outil : la source garde TOUT ce que le modèle a lu
                if text:
                    s["text"] = _merge_lines(s["text"], text)
                return s["n"]
        t = self.con.execute("SELECT title FROM articles WHERE id=?", (article_id,)).fetchone()
        n = len(self.sources) + 1
        self.sources.append({"n": n, "kind": kind, "article_id": article_id, "passage_id": passage_id, "title": title,
                             "section": section, "url": wiki_url(t[0]) if t else None, "text": text})
        return n


class ToolError(Exception):
    """Erreur renvoyée au modèle (mauvais argument, entité inconnue…) : il peut se corriger."""


def _int(args: dict, key: str) -> int:
    try:
        return int(args[key])
    except KeyError:
        raise ToolError(f"missing required argument {key!r}") from None
    except (TypeError, ValueError):
        raise ToolError(f"{key} must be an integer, got {args[key]!r}") from None


def _merge_lines(old: str, new: str) -> str:
    """Ajoute à `old` les lignes de `new` absentes ; une ligne qui en prolonge une autre (résumé plus long) la remplace."""
    lines = old.split("\n") if old else []
    for ln in new.split("\n"):
        if not ln or any(ln in x for x in lines):
            continue
        for i, x in enumerate(lines):
            if ln.startswith(x.rstrip(".… ")) or ln.split(":")[0] == x.split(":")[0] and ":" in ln and ":" in x \
                    and ln.split(":")[0] in ("type", "born", "died"):
                lines[i] = ln
                break
        else:
            lines.append(ln)
    return "\n".join(lines)


def entity_text(c: dict) -> str:
    """Texte de source d'une fiche d'entité = exactement les champs que le modèle a reçus (pour le juge et l'UI)."""
    parts = [c.get("summary") or ""]
    for k in ("type", "born", "died", "species", "homeworld", "gender", "affiliation"):
        v = c.get(k)
        if v:
            parts.append(f"{k}: {', '.join(map(str, v)) if isinstance(v, list) else v}")
    for k, items in (c.get("relations") or {}).items():
        parts.append(f"{k}: {', '.join(i['name'] for i in items)}")
    return "\n".join(p for p in parts if p)


def find_entity(ctx: ToolContext, args: dict) -> dict:
    name = str(args.get("name") or "").strip()
    if not name:
        raise ToolError("missing required argument 'name'")
    cands = entities.find(ctx.con, name, ctx.continuity)
    if not cands:
        return {"candidates": [], "hint": "no entity with that name in the knowledge base"}
    for c in cands:  # le modèle lit ces résumés : ils doivent être citables (sinon il cite un [n] inexistant)
        c["source"] = ctx.cite("entity", c["entity_id"], c["name"], entity_text(c))
    exact = [c for c in cands if c["match"] == "exact"]
    return {"candidates": cands, "ambiguous": len(exact) > 1 or (not exact and len(cands) > 1)}


def get_entity(ctx: ToolContext, args: dict) -> dict:
    c = entities.card(ctx.con, _int(args, "entity_id"))
    if not c:
        raise ToolError(f"no entity with id {args['entity_id']}")
    c["source"] = ctx.cite("entity", c["entity_id"], c["name"], entity_text(c))
    return c


def get_relations(ctx: ToolContext, args: dict) -> dict:
    eid = _int(args, "entity_id")
    a = entities.get(ctx.con, eid)
    if not a:
        raise ToolError(f"no entity with id {eid}")
    rels = entities.kb_relations(ctx.con, eid)
    if args.get("relation"):
        rels = {k: v for k, v in rels.items() if k == args["relation"]}
    at = None
    if args.get("at_date"):
        try:
            at = entities.parse_year(args["at_date"])
        except ValueError as e:
            raise ToolError(str(e)) from None
        for items in rels.values():
            for it in items:
                b = entities.parse_year(it.get("born")) if it.get("born") else None
                d = entities.parse_year(it.get("died")) if it.get("died") else None
                it["alive_at_date"] = None if b is None and d is None else (b is None or b <= at) and (d is None or d >= at)
    n = ctx.cite("entity", eid, a["name"], "; ".join(f"{k}: {', '.join(i['name'] for i in v)}" for k, v in rels.items()))
    return {"entity": a["name"], "relations": rels, "source": n, **({"at_date": entities.fmt_year(at)} if at is not None else {})}


def find_path(ctx: ToolContext, args: dict) -> dict:
    a, b = _int(args, "from_id"), _int(args, "to_id")
    if not entities.get(ctx.con, a) or not entities.get(ctx.con, b):
        raise ToolError("unknown entity id; call find_entity first")
    fields = entities.KB_REL_FIELDS
    q = ",".join("?" * len(fields))
    prev: dict[int, tuple[int, str] | None] = {a: None}
    frontier = deque([(a, 0)])
    while frontier and len(prev) < 20000:
        node, depth = frontier.popleft()
        if node == b:
            break
        if depth >= 4:
            continue
        edges = ctx.con.execute(
            f"SELECT dst_id, field FROM relations WHERE src_id=? AND field IN ({q}) AND dst_id IS NOT NULL "
            f"UNION SELECT src_id, field || '(reverse)' FROM relations WHERE dst_id=? AND field IN ({q})",
            (node, *fields, node, *fields),
        ).fetchall()
        for nxt, f in edges:
            if nxt not in prev:
                prev[nxt] = (node, f)
                frontier.append((nxt, depth + 1))
    if b not in prev:
        return {"path": None, "hint": "no chain of at most 4 family/master links"}
    chain, cur = [], b
    while prev[cur] is not None:
        p, f = prev[cur]
        chain.append({"from": entities.get(ctx.con, p)["name"], "link": f, "to": entities.get(ctx.con, cur)["name"]})
        cur = p
    return {"path": chain[::-1], "length": len(chain)}


def search_passages(ctx: ToolContext, args: dict) -> dict:
    query = str(args.get("query") or "").strip()
    if not query:
        raise ToolError("missing required argument 'query'")
    r = retrieve(ctx.con, query, ctx.retrieval_mode, ctx.continuity, k=5)
    ctx.retrieved.append([h.passage_id for h in r.hits])
    out = []
    for h in r.hits:
        text = h.text[:PASSAGE_CHARS]
        n = ctx.cite("passage", h.article_id, h.title, text, h.section, h.passage_id)
        out.append({"source": n, "passage_id": h.passage_id, "title": h.title, "section": h.section, "text": text})
    return {"passages": out} if out else {"passages": [], "hint": "nothing found"}


def list_notebook(ctx: ToolContext, args: dict) -> dict:
    rows = notebook.list_entries(ctx.nb, ctx.notebook_id)
    for r in rows:
        r["at_date"] = entities.fmt_year(r["at_date"])
    return {"entries": rows}


READ_TOOLS = {
    "find_entity": find_entity, "get_entity": get_entity, "get_relations": get_relations,
    "find_path": find_path, "search_passages": search_passages, "list_notebook": list_notebook,
}


def validate_write(ctx: ToolContext, name: str, args: dict) -> dict:
    """Règles métier ; renvoie l'entrée normalisée (pour la confirmation) ou lève RuleError."""
    if name == "add_relation":
        return rules.check_add(ctx.con, ctx.nb, ctx.notebook_id, args, ctx.continuity)
    return rules.check_remove(ctx.nb, ctx.notebook_id, args)


def execute_write(ctx: ToolContext, name: str, args: dict, run_id: str) -> dict:
    """Appelé UNIQUEMENT après confirmation explicite de l'utilisateur ; re-valide avant d'écrire."""
    entry = validate_write(ctx, name, args)
    if name == "add_relation":
        eid = notebook.add(ctx.nb, ctx.notebook_id, entry, run_id)
        return {"ok": True, "entry_id": eid, "recorded": rules.describe(name, entry)}
    notebook.remove(ctx.nb, ctx.notebook_id, entry["id"], run_id)
    return {"ok": True, "removed": rules.describe(name, entry)}
