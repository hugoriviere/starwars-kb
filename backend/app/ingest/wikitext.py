"""Outils de parsing du wikitext de Wookieepedia.

Volontairement à base de regex + comptage d'accolades : mwparserfromhell sur des
articles de 1 Mo serait trop lent pour 237 000 pages. On n'analyse que ce qui sert.
"""
from __future__ import annotations

import re

# --- Continuité -------------------------------------------------------------

TOP_RE = re.compile(r"^\s*\{\{Top\|?([^}]*)\}\}")
REAL_WORLD_FLAGS = {"real", "rwm", "rwp", "rwc"}
# Icônes d'ère du bandeau {{Top}} (surtout Legends)
ERA_FLAGS = {
    "pre": "Pre-Republic", "btr": "Before the Republic", "old": "Old Republic",
    "imp": "Rise of the Empire", "reb": "Rebellion", "new": "New Republic",
    "njo": "New Jedi Order", "lgc": "Legacy", "inf": "Infinities",
}


def top_flags(text: str) -> list[str]:
    m = TOP_RE.match(text)
    return [f.strip() for f in m.group(1).split("|")] if m else []


def continuity(title: str, flags: list[str]) -> str:
    """'canon' | 'legends' | 'real' (monde réel : livres, acteurs…)."""
    if title.endswith("/Legends") or "leg" in flags or "ncl" in flags:
        return "legends"
    if REAL_WORLD_FLAGS & set(flags):
        return "real"
    return "canon"


def display_title(title: str) -> str:
    """'Tatooine/Legends' -> 'Tatooine' ; 'Old Corellian Run/Canon' -> 'Old Corellian Run'."""
    for suffix in ("/Legends", "/Canon"):
        if title.endswith(suffix):
            return title[: -len(suffix)]
    return title


# --- Templates --------------------------------------------------------------


def find_template(text: str, names: set[str], start: int = 0, max_scan: int = 60000) -> tuple[str, str] | None:
    """Trouve le premier template dont le nom est dans `names`.
    Retourne (nom, contenu interne) avec accolades équilibrées."""
    for m in re.finditer(r"\{\{\s*([^|{}\n]+?)\s*(?=[|}\n])", text[start : start + max_scan]):
        name = m.group(1).strip()
        if name in names:
            begin = start + m.start()
            end = matching_braces(text, begin)
            if end is None:
                return None
            return name, text[begin + 2 : end - 2]
    return None


def matching_braces(text: str, begin: int) -> int | None:
    """Index juste après le '}}' qui ferme le '{{' situé à `begin`."""
    depth, i, n = 0, begin, len(text)
    while i < n - 1:
        two = text[i : i + 2]
        if two == "{{":
            depth += 1
            i += 2
        elif two == "}}":
            depth -= 1
            i += 2
            if depth == 0:
                return i
        else:
            i += 1
    return None


def split_params(body: str) -> dict[str, str]:
    """Découpe le contenu d'un template en paramètres nommés (niveau 0 seulement)."""
    parts, depth_brace, depth_link, cur = [], 0, 0, []
    i = 0
    while i < len(body):
        two = body[i : i + 2]
        if two == "{{":
            depth_brace += 1; cur.append(two); i += 2; continue
        if two == "}}":
            depth_brace -= 1; cur.append(two); i += 2; continue
        if two == "[[":
            depth_link += 1; cur.append(two); i += 2; continue
        if two == "]]":
            depth_link -= 1; cur.append(two); i += 2; continue
        ch = body[i]
        if ch == "|" and depth_brace == 0 and depth_link == 0:
            parts.append("".join(cur)); cur = []
        else:
            cur.append(ch)
        i += 1
    parts.append("".join(cur))
    params: dict[str, str] = {}
    for p in parts[1:]:  # parts[0] = nom du template
        if "=" in p:
            k, v = p.split("=", 1)
            params[k.strip().lower()] = v.strip()
    return params


# --- Nettoyage de valeurs ----------------------------------------------------

REF_RE = re.compile(r"<ref[^>/]*/>|<ref[^>]*>.*?</ref>", re.S)
COMMENT_RE = re.compile(r"<!--.*?-->", re.S)
LINK_RE = re.compile(r"\[\[([^\[\]|]+)(?:\|([^\[\]]*))?\]\]")
FILE_RE = re.compile(r"\[\[(?:File|Image):[^\[\]]*(?:\[\[[^\]]*\]\][^\[\]]*)*\]\]", re.I)
HTML_RE = re.compile(r"<[^>]+>")
C_TEMPLATE_RE = re.compile(r"\{\{C\|([^{}]*)\}\}")
TEMPLATE_RE = re.compile(r"\{\{[^{}]*\}\}")
EXTLINK_RE = re.compile(r"\[https?://[^\s\]]+\s*([^\]]*)\]")


def strip_noise(s: str) -> str:
    s = COMMENT_RE.sub("", s)
    s = REF_RE.sub("", s)
    s = FILE_RE.sub("", s)
    return s


def link_targets(s: str) -> list[str]:
    """Cibles des liens internes, dans l'ordre, sans doublons, hors fichiers/catégories."""
    out: list[str] = []
    for m in LINK_RE.finditer(strip_noise(s)):
        t = m.group(1).strip()
        if ":" in t and t.split(":", 1)[0].lower() in {"file", "image", "category", "wikipedia", "w"}:
            continue
        t = t.split("#", 1)[0].replace("_", " ").strip()
        if t:
            t = t[0].upper() + t[1:]
            if t not in out:
                out.append(t)
    return out


def to_text(s: str) -> str:
    """Wikitext -> texte lisible (pour valeurs d'infobox et passages)."""
    s = strip_noise(s)
    s = C_TEMPLATE_RE.sub(r"(\1)", s)
    for _ in range(4):  # templates imbriqués
        s2 = TEMPLATE_RE.sub("", s)
        if s2 == s:
            break
        s = s2
    s = LINK_RE.sub(lambda m: (m.group(2) or m.group(1)).strip(), s)
    s = EXTLINK_RE.sub(r"\1", s)
    s = s.replace("'''", "").replace("''", "")
    s = s.replace("&dagger;", "†").replace("&nbsp;", " ").replace("&mdash;", "—").replace("&ndash;", "–")
    s = HTML_RE.sub(" ", s)
    s = re.sub(r"^[*#:;]+\s*", "", s, flags=re.M)
    s = re.sub(r"[ \t]+", " ", s)
    return s.strip()


def list_values(s: str) -> list[str]:
    """Valeur d'infobox en liste (puces '*' ou séparateurs)."""
    lines = [to_text(x) for x in re.split(r"\n\*+|^\*+", strip_noise(s), flags=re.M)]
    return [x.strip(" ,;") for x in lines if x.strip(" ,;")]


# --- Article -> texte par sections --------------------------------------------

SECTION_RE = re.compile(r"^(==+)\s*(.+?)\s*\1\s*$", re.M)
SKIP_SECTIONS = {
    "appearances", "non-canon appearances", "sources", "notes and references",
    "external links", "behind the scenes", "bibliography", "collections",
}


def article_sections(text: str) -> list[tuple[str, str]]:
    """Découpe l'article en (titre de section, texte propre). L'intro = 'Introduction'.
    Les sections bibliographiques sont ignorées. Les templates de tête (infobox) sont retirés."""
    body = strip_noise(text)
    # retire les templates de niveau 0 (infobox, bandeaux) en les sautant proprement
    out_chars, i, n = [], 0, len(body)
    while i < n:
        if body.startswith("{{", i):
            end = matching_braces(body, i)
            if end is None:
                break
            i = end
            continue
        if body.startswith("{|", i):  # tableaux wiki
            j = body.find("|}", i)
            i = n if j == -1 else j + 2
            continue
        out_chars.append(body[i])
        i += 1
    body = "".join(out_chars)
    sections: list[tuple[str, str]] = []
    pos, current = 0, "Introduction"
    skipping = False
    for m in SECTION_RE.finditer(body):
        if not skipping:
            sections.append((current, body[pos : m.start()]))
        current = to_text(m.group(2))
        level = len(m.group(1))
        if level == 2:
            skipping = current.lower() in SKIP_SECTIONS
        pos = m.end()
    if not skipping:
        sections.append((current, body[pos:]))
    cleaned = []
    for title, raw in sections:
        txt = to_text(re.sub(r"\[\[Category:[^\]]*\]\]", "", raw))
        txt = re.sub(r"\n{3,}", "\n\n", txt).strip()
        if len(txt) > 40:
            cleaned.append((title, txt))
    return cleaned


def section_raw(text: str, name: str) -> str | None:
    """Wikitext brut d'une section de niveau 2 (ex. 'Events' d'une page d'année)."""
    m = re.search(rf"^==\s*{re.escape(name)}\s*==\s*$", text, re.M)
    if not m:
        return None
    nxt = re.search(r"^==[^=].*?==\s*$", text[m.end() :], re.M)
    return text[m.end() : m.end() + nxt.start()] if nxt else text[m.end() :]


def bullets(raw: str) -> list[str]:
    """Puces de premier niveau d'une section (les sous-puces sont rattachées au parent)."""
    items: list[str] = []
    for line in raw.splitlines():
        if line.startswith("*") and not line.startswith("**"):
            items.append(line[1:].strip())
        elif line.startswith("**") and items:
            items[-1] += " " + line.lstrip("*").strip()
    return items
