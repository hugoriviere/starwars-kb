"""Annotation humaine de 20 verdicts du juge LLM, pour mesurer l'accord juge/humain (kappa de Cohen).

    python scripts/annotate_judge.py sample results/<stamp> [--n 20]   # tire 20 cas -> eval/judge_to_annotate.jsonl
    python scripts/annotate_judge.py annotate                          # annotation interactive dans le terminal
    python eval.py --resume results/<stamp>                            # recalcule summary avec la calibration

Le tirage est stratifié (exactitude / fidélité / comportement, plusieurs niveaux) et le verdict du juge est
CACHÉ pendant l'annotation pour ne pas influencer l'annotateur. Chaque annotation est écrite au fur et à
mesure dans eval/judge_annotations.jsonl (id, level, field, label, annotator) : on peut s'arrêter et reprendre.
"""
from __future__ import annotations

import argparse
import json
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TODO = ROOT / "eval" / "judge_to_annotate.jsonl"
ANN = ROOT / "eval" / "judge_annotations.jsonl"
FIELDS = {"correct_judge": "correct", "faithful": "faithful", "behavior_judge": "behavior"}
QUOTAS = {"correct_judge": 8, "faithful": 6, "behavior_judge": 6}


def _jsonl(p: Path) -> list[dict]:
    return [json.loads(x) for x in p.read_text(encoding="utf-8").splitlines() if x.strip()] if p.exists() else []


def sample(run_dir: Path, n: int, seed: int) -> None:
    cases = {c["id"]: c for c in _jsonl(ROOT / "tests.jsonl")}
    pool: dict[str, list] = {f: [] for f in FIELDS}
    for f in sorted(run_dir.glob("raw_level*.jsonl")):
        for r in _jsonl(f):
            for field in FIELDS:
                if field in r.get("score", {}):
                    pool[field].append(r)
    rng = random.Random(seed)
    scale = n / sum(QUOTAS.values())
    out = []
    for field, rows in pool.items():
        rng.shuffle(rows)
        for r in rows[: round(QUOTAS[field] * scale)]:
            c = cases.get(r["id"], {})
            out.append({"id": r["id"], "level": r["level"], "field": field, "question": c.get("question"),
                        "reference": c.get("answer"), "expect": c.get("expect"), "answer": r.get("answer"),
                        "sources": [s for s in r.get("sources", []) if s.get("n") in set(r.get("cited", []) or [])]
                        or r.get("sources", [])[:5]})
    TODO.write_text("\n".join(json.dumps(x, ensure_ascii=False) for x in out) + "\n", encoding="utf-8")
    print(f"{len(out)} cases -> {TODO.relative_to(ROOT)}  ({ {f: sum(x['field'] == f for x in out) for f in FIELDS} })")


def annotate(annotator: str) -> None:
    done = {(a["id"], a["level"], a["field"]) for a in _jsonl(ANN)}
    todo = [x for x in _jsonl(TODO) if (x["id"], x["level"], x["field"]) not in done]
    print(f"{len(todo)} cases left. Answer with the letter; q to stop.\n")
    for i, x in enumerate(todo, 1):
        print("=" * 100)
        print(f"[{i}/{len(todo)}] {x['id']}  level {x['level']}  — {FIELDS[x['field']].upper()}")
        print(f"QUESTION : {x['question']}")
        if x["field"] == "correct_judge":
            print(f"REFERENCE: {x['reference']}")
        if x["field"] == "behavior_judge":
            print(f"EXPECTED : {x['expect']}  (shown only as context: label what the answer DOES)")
        print(f"ANSWER   :\n{x['answer']}\n")
        if x["field"] == "faithful":
            for s in x["sources"]:
                print(f"  [{s.get('n')}] {s.get('title')}: {str(s.get('text', ''))[:700]}\n")
            prompt, choices = "Every claim supported by the cited sources? (y/n) ", {"y": True, "n": False}
        elif x["field"] == "correct_judge":
            prompt, choices = "Answer correct w.r.t. the reference? (y/n) ", {"y": True, "n": False}
        else:
            prompt = "Behaviour: (a)nswer, a(b)stain, (c)larify, (r)efuse ? "
            choices = {"a": "answer", "b": "abstain", "c": "clarify", "r": "refuse"}
        while (k := input(prompt).strip().lower()) not in choices:
            if k == "q":
                return
        with ANN.open("a", encoding="utf-8") as f:
            f.write(json.dumps({"id": x["id"], "level": x["level"], "field": x["field"], "label": choices[k],
                                "annotator": annotator}, ensure_ascii=False) + "\n")
    print("done ->", ANN.relative_to(ROOT))


def main() -> None:
    sys.stdout.reconfigure(encoding="utf-8")
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("sample")
    s.add_argument("run_dir", type=Path)
    s.add_argument("--n", type=int, default=20)
    s.add_argument("--seed", type=int, default=0)
    a = sub.add_parser("annotate")
    a.add_argument("--annotator", default="team")
    args = ap.parse_args()
    if args.cmd == "sample":
        sample(args.run_dir, args.n, args.seed)
    else:
        annotate(args.annotator)


if __name__ == "__main__":
    main()
