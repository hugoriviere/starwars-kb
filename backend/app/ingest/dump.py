"""Lecture en flux du dump XML MediaWiki (plusieurs Go : jamais chargé en entier)."""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from lxml import etree


@dataclass
class Page:
    page_id: int
    title: str
    ns: int
    text: str
    redirect: str | None  # titre cible si la page est une redirection


def _local(tag: str) -> str:
    return tag.rsplit("}", 1)[-1]


def iter_pages(path: Path, namespaces: set[int] | None = None) -> Iterator[Page]:
    """Itère sur les pages du dump. `namespaces=None` = toutes ; {0} = articles seulement."""
    ctx = etree.iterparse(str(path), events=("end",), tag="{*}page", huge_tree=True)
    for _, elem in ctx:
        fields: dict[str, str | None] = {"title": None, "ns": "0", "id": None, "text": "", "redirect": None}
        for child in elem:
            name = _local(child.tag)
            if name in ("title", "ns", "id"):
                fields[name] = child.text
            elif name == "redirect":
                fields["redirect"] = child.get("title")
            elif name == "revision":
                for rc in child:
                    if _local(rc.tag) == "text":
                        fields["text"] = rc.text or ""
        ns = int(fields["ns"] or 0)
        if namespaces is None or ns in namespaces:
            yield Page(
                page_id=int(fields["id"] or 0),
                title=fields["title"] or "",
                ns=ns,
                text=fields["text"] or "",
                redirect=fields["redirect"],
            )
        # libère la mémoire au fil de l'eau
        elem.clear()
        while elem.getprevious() is not None:
            del elem.getparent()[0]
