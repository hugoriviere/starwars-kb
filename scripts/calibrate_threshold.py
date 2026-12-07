"""Calibre le seuil d'abstention du niveau 1 sur le jeu de DÉVELOPPEMENT (pas sur tests.jsonl).

    python scripts/calibrate_threshold.py [--max-false-abstention 0.05]

Positifs : questions Canon de eval/questions.json (la réponse est dans la base).
Négatifs : questions plausibles mais dont la réponse n'existe pas (liste ci-dessous, distincte de tests.jsonl).
Pour chaque question on prend la meilleure similarité cosinus de la recherche dense, puis on balaie le seuil :
on retient le seuil qui maximise l'exactitude équilibrée avec au plus X % de fausses abstentions.
Résultat écrit dans eval/threshold_calibration.json ; reporter la valeur dans SWKB_ABSTAIN_THRESHOLD.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.search import dense_index  # noqa: E402

DEV_ABSENT = [
    "Who won the Podrace of Kessendra Flats in 40 BBY?",
    "What was the name of Obi-Wan Kenobi's daughter?",
    "Which Sith Lord ruled the planet Thaloria Minor?",
    "How many moons does the planet Brevix Nine have?",
    "Who was the first Jedi to tame a krayt dragon on Naboo?",
    "What is Darth Vader's favourite food?",
    "Which bounty hunter married Mon Mothma?",
    "Who commanded the Imperial garrison on the moon Zephrel?",
    "What was the name of Yoda's younger brother?",
    "Which droid model was built by the Quarren Engineering Guild in 5 ABY?",
    "Who designed the Mandalorian starship Vel'karr Spear?",
    "What instrument did Boba Fett play as a child?",
]


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--continuity", default="canon")
    ap.add_argument("--max-false-abstention", type=float, default=0.05)
    args = ap.parse_args()

    dev = json.loads((ROOT / "eval" / "questions.json").read_text(encoding="utf-8"))
    pos = [d["q"] for d in dev if d.get("continuity", "canon") == args.continuity]
    rows = []
    for label, qs in (("answerable", pos), ("absent", DEV_ABSENT)):
        for q in qs:
            hits = dense_index.search(q, args.continuity, 1)
            rows.append({"q": q, "label": label, "best": round(float(hits[0][1]), 4) if hits else 0.0})
            print(f"{rows[-1]['best']:.3f}  {label:10s}  {q}")

    def stats(t: float) -> dict:
        p = [r for r in rows if r["label"] == "answerable"]
        n = [r for r in rows if r["label"] == "absent"]
        false_abs = sum(r["best"] < t for r in p) / len(p)
        abst = sum(r["best"] < t for r in n) / len(n)
        return {"threshold": round(t, 3), "abstention": round(abst, 3), "false_abstention": round(false_abs, 3),
                "balanced_acc": round((abst + 1 - false_abs) / 2, 3)}

    grid = [stats(t / 100) for t in range(30, 91)]
    ok = [g for g in grid if g["false_abstention"] <= args.max_false_abstention] or grid
    best = max(ok, key=lambda g: (g["balanced_acc"], g["threshold"]))
    print("\nchosen:", best)
    st = dense_index.status(args.continuity)
    if not st["complete"]:
        print(f"WARNING: index incomplete ({st['indexed']}/{st['total']}) — recalibrate once it is built")
    out = {"chosen": best, "max_false_abstention": args.max_false_abstention, "grid": grid, "questions": rows,
           "index_status": st}
    (ROOT / "eval" / "threshold_calibration.json").write_text(json.dumps(out, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"-> eval/threshold_calibration.json ; set SWKB_ABSTAIN_THRESHOLD={best['threshold']}")


if __name__ == "__main__":
    main()
