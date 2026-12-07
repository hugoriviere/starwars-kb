"""Règles métier du carnet, vérifiées par du CODE (jamais déléguées au LLM).

Une action d'écriture n'est proposée à l'utilisateur que si toutes les règles passent ;
elle est re-vérifiée juste avant l'exécution (l'état a pu changer entre-temps).
Chaque violation est renvoyée au modèle sous forme d'erreur lisible : il peut corriger
(autre source, autre date) ou expliquer le refus à l'utilisateur.
"""
from __future__ import annotations

import sqlite3

from app.agent import entities, notebook

# relation -> (symétrique ?, description pour le schéma d'outil)
RELATIONS = {
    "parent_of": (False, "src is a parent of dst"),
    "master_of": (False, "src was the master/teacher of dst"),
    "sibling_of": (True, "src and dst are siblings"),
    "partner_of": (True, "src and dst were romantic partners or spouses"),
    "met": (True, "src and dst met in person (at_date recommended)"),
    "fought": (True, "src and dst fought each other (at_date recommended)"),
}


class RuleError(ValueError):
    """Violation d'une règle métier ; le message est montré au modèle et à l'utilisateur."""


def _entity(con: sqlite3.Connection, entity_id, role: str, continuity: str):
    try:
        entity_id = int(entity_id)
    except (TypeError, ValueError):
        raise RuleError(f"{role}: entity_id must be an integer returned by find_entity, got {entity_id!r}") from None
    a = entities.get(con, entity_id)
    if not a:
        raise RuleError(f"{role}: no entity with id {entity_id}; call find_entity first")
    if a["continuity"] != continuity:
        raise RuleError(f"{role}: {a['name']} is a {a['continuity']} article, the notebook is {continuity}")
    return a


def check_add(
    con: sqlite3.Connection, nb: sqlite3.Connection, notebook_id: str, args: dict, continuity: str = "canon"
) -> dict:
    """Valide une demande add_relation ; renvoie l'entrée normalisée prête à écrire, sinon RuleError."""
    rel = args.get("relation")
    if rel not in RELATIONS:
        raise RuleError(f"relation must be one of {sorted(RELATIONS)}, got {rel!r}")
    src = _entity(con, args.get("src_id"), "src_id", continuity)
    dst = _entity(con, args.get("dst_id"), "dst_id", continuity)
    if src["id"] == dst["id"]:
        raise RuleError("an entity cannot be related to itself")

    # R : date lisible, et les deux entités vivantes à cette date
    at = entities.parse_year(args.get("at_date")) if args.get("at_date") not in (None, "") else None
    (sb, sd), (db_, dd) = entities.lifespan(con, src["id"]), entities.lifespan(con, dst["id"])
    if at is not None:
        for ent, (b, d) in ((src, (sb, sd)), (dst, (db_, dd))):
            if b is not None and at < b:
                raise RuleError(f"{ent['name']} was not yet born in {entities.fmt_year(at)} (born {entities.fmt_year(b)})")
            if d is not None and at > d:
                raise RuleError(f"{ent['name']} was already dead in {entities.fmt_year(at)} (died {entities.fmt_year(d)})")
    # R : leurs vies se recouvrent (sinon ni rencontre, ni combat, ni apprentissage)
    if sb is not None and dd is not None and sb > dd or db_ is not None and sd is not None and db_ > sd:
        raise RuleError(f"{src['name']} and {dst['name']} were never alive at the same time")
    # R : un parent est né avant son enfant
    if rel == "parent_of" and sb is not None and db_ is not None and sb >= db_:
        raise RuleError(
            f"{src['name']} (born {entities.fmt_year(sb)}) cannot be a parent of {dst['name']} "
            f"(born {entities.fmt_year(db_)})"
        )

    # R : source citée, existante, et qui nomme bien les deux entités
    pid = args.get("source_passage_id")
    if pid in (None, ""):
        raise RuleError("source_passage_id is required: cite the passage (from search_passages) that supports the relation")
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        raise RuleError(f"source_passage_id must be an integer, got {pid!r}") from None
    p = con.execute(
        "SELECT p.text, p.article_id, a.continuity FROM passages p JOIN articles a ON a.id=p.article_id WHERE p.id=?",
        (pid,),
    ).fetchone()
    if not p:
        raise RuleError(f"source passage {pid} does not exist")
    for ent in (src, dst):
        if p[1] != ent["id"] and not entities.mentions(con, p[0], ent["id"]):
            raise RuleError(f"source passage {pid} does not mention {ent['name']}; cite a passage naming both entities")

    # R : pas de doublon (dans les deux sens pour les relations symétriques)
    symmetric = RELATIONS[rel][0]
    for e in notebook.list_entries(nb, notebook_id):
        same = e["relation"] == rel and (
            (e["src_id"], e["dst_id"]) == (src["id"], dst["id"])
            or symmetric and (e["src_id"], e["dst_id"]) == (dst["id"], src["id"])
        )
        if same:
            raise RuleError(f"duplicate: entry #{e['id']} already records {src['name']} {rel} {dst['name']}")

    return {
        "relation": rel, "src_id": src["id"], "src_name": src["name"], "dst_id": dst["id"], "dst_name": dst["name"],
        "at_date": at, "source_passage_id": pid, "note": (args.get("note") or "")[:300] or None,
    }


def check_remove(nb: sqlite3.Connection, notebook_id: str, args: dict) -> dict:
    try:
        eid = int(args.get("entry_id"))
    except (TypeError, ValueError):
        raise RuleError(f"entry_id must be an integer from list_notebook, got {args.get('entry_id')!r}") from None
    for e in notebook.list_entries(nb, notebook_id):
        if e["id"] == eid:
            return e
    raise RuleError(f"no entry #{eid} in the notebook; call list_notebook to see the entries")


def describe(action: str, e: dict) -> str:
    """Phrase montrée à l'utilisateur pour confirmer."""
    if action == "add_relation":
        when = f" (in {entities.fmt_year(e['at_date'])})" if e.get("at_date") is not None else ""
        return f"Add to notebook: {e['src_name']} —{e['relation']}→ {e['dst_name']}{when}, source passage #{e['source_passage_id']}"
    return f"Remove notebook entry #{e['id']}: {e['src_name']} —{e['relation']}→ {e['dst_name']}"
