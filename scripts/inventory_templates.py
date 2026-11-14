"""Inventaire du dump : quels templates d'infobox existent, avec quelle fréquence,
combien d'articles Canon / Legends. On mesure avant d'écrire l'extracteur.

Usage : python scripts/inventory_templates.py [limite_pages]
"""
import json
import re
import sys
import time
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))

from app import config  # noqa: E402
from app.ingest.dump import iter_pages  # noqa: E402

# Premier template de l'article, en tête de ligne : c'est en général l'infobox.
TEMPLATE_RE = re.compile(r"^\{\{\s*([^|}\n]+?)\s*(?:\||\n|\}\})", re.M)


def main(limit: int | None) -> None:
    first_templates: Counter[str] = Counter()
    all_templates: Counter[str] = Counter()
    stats = Counter()
    examples: dict[str, str] = {}
    t0 = time.perf_counter()
    for i, page in enumerate(iter_pages(config.DUMP_XML, namespaces={0})):
        if limit and i >= limit:
            break
        if page.redirect:
            stats["redirects"] += 1
            continue
        stats["articles"] += 1
        stats["legends" if page.title.endswith("/Legends") else "canon_or_other"] += 1
        names = [m.group(1).strip() for m in TEMPLATE_RE.finditer(page.text[:20000])]
        all_templates.update(set(names))
        # l'infobox = premier template qui n'est pas un bandeau de maintenance/navigation
        for n in names:
            low = n.lower()
            if low in {"top", "eras", "otheruses", "for", "redirect", "update", "cleanup", "dablink", "quote"} or low.startswith(("top|", "otheruse")):
                continue
            first_templates[n] += 1
            examples.setdefault(n, page.title)
            break
    dt = time.perf_counter() - t0
    out = {
        "stats": dict(stats),
        "seconds": round(dt, 1),
        "infobox_candidates": first_templates.most_common(80),
        "examples": {k: examples[k] for k, _ in first_templates.most_common(80)},
        "frequent_templates": all_templates.most_common(80),
    }
    dest = config.DATA_DIR / "processed" / "inventory.json"
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(json.dumps(out["stats"]), f"{dt:.0f}s")
    for name, n in first_templates.most_common(45):
        print(f"{n:7d}  {name:35s}  ex: {examples[name]}")


if __name__ == "__main__":
    main(int(sys.argv[1]) if len(sys.argv) > 1 else None)
