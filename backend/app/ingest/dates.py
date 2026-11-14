"""Normalisation des dates galactiques.

Convention : un nombre d'années relatif à la bataille de Yavin.
  19 BBY -> -19   |   4 ABY -> 4   |   0 BBY / 0 ABY -> 0
Une date peut être une plage (start, end) et avoir une précision :
  'exact' | 'approx' (c., circa, around) | 'before' / 'after' | 'range'.
Ce qu'on ne sait pas lire est renvoyé à None (et journalisé par l'appelant), jamais deviné.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.ingest.wikitext import link_targets, to_text


@dataclass(frozen=True)
class GalacticDate:
    start: float
    end: float
    precision: str  # exact | approx | range | before | after

    @property
    def label(self) -> str:
        def one(v: float) -> str:
            v = int(v) if float(v).is_integer() else v
            return f"{abs(v)} BBY" if v < 0 else f"{v} ABY"
        prefix = {"approx": "c. ", "before": "before ", "after": "after "}.get(self.precision, "")
        if self.start == self.end:
            return prefix + one(self.start)
        return f"{prefix}{one(self.start)} – {one(self.end)}"


# Le lookbehind empêche de commencer au milieu d'un nombre ('1032' lu '032').
NUM = r"(?<![\d,.])(\d+(?:,\d{3})*(?:\.\d+)?)"
ERA = r"(BBY|ABY|BrS|ARS)"
YEAR_RE = re.compile(rf"{NUM}\s*{ERA}")
RANGE_RE = re.compile(rf"{NUM}\s*(?:{ERA})?\s*(?:–|-|—|to|and)\s*{NUM}\s*{ERA}")
APPROX_RE = re.compile(r"\b(c\.|ca\.|circa|around|approximately|about)\s*", re.I)
BEFORE_RE = re.compile(r"\b(before|prior to|by)\b", re.I)
AFTER_RE = re.compile(r"\b(after|following)\b", re.I)


def _value(num: str, era: str) -> float | None:
    n = float(num.replace(",", ""))
    if era == "BBY":
        return -n
    if era == "ABY":
        return n
    return None  # autres calendriers (BrS/ARS = Ruusan) : non gérés pour l'instant


def parse_date(raw: str) -> GalacticDate | None:
    """Parse la PREMIÈRE date d'une valeur d'infobox ou d'un titre de page d'année."""
    if not raw:
        return None
    d = _parse_text(to_text(raw))
    if d is None:
        # ex. '[[22 BBY|13:3:14]]' : l'année est dans la cible du lien, pas dans le texte affiché
        for target in link_targets(raw):
            y = year_page(target)
            if y is not None:
                return GalacticDate(y, y, "exact")
    return d


def _parse_text(text: str) -> GalacticDate | None:
    text = text.split("(")[0] if YEAR_RE.search(text.split("(")[0]) else text
    m = RANGE_RE.search(text)
    if m:
        a_num, a_era, b_num, b_era = m.groups()
        a = _value(a_num, a_era or b_era)
        b = _value(b_num, b_era)
        if a is not None and b is not None:
            lo, hi = min(a, b), max(a, b)
            head = text[: m.start() + 1]
            if APPROX_RE.search(head):
                precision = "approx"
            elif BEFORE_RE.search(head):  # « …before the crisis of 24–22 BBY »
                precision = "before"
            else:
                precision = "range"
            return GalacticDate(lo, hi, precision)
    m = YEAR_RE.search(text)
    if not m:
        return None
    v = _value(*m.groups())
    if v is None:
        return None
    before_text = text[: m.start()]
    if APPROX_RE.search(before_text):
        precision = "approx"
    elif BEFORE_RE.search(before_text):
        precision = "before"
    elif AFTER_RE.search(before_text):
        precision = "after"
    else:
        precision = "exact"
    return GalacticDate(v, v, precision)


YEAR_TITLE_RE = re.compile(r"^(\d{1,3}(?:,\d{3})*) (BBY|ABY)(/Legends)?$")


def year_page(title: str) -> float | None:
    """'19 BBY' -> -19 ; '4 ABY/Legends' -> 4 ; autre titre -> None."""
    m = YEAR_TITLE_RE.match(title)
    return _value(m.group(1), m.group(2)) if m else None
