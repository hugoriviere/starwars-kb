"""Évaluation du mode Questions-réponses sur eval/questions.json.

Note chaque réponse : contient-elle un des mots attendus ? cite-t-elle au moins une source ?
Mesure aussi la qualité du contexte (le mot attendu est-il présent dans les sources ?),
ce qui sépare les erreurs de RECHERCHE des erreurs de GÉNÉRATION.

Usage : python scripts/eval_qa.py [--limit N] [--retrieval-only]
"""
import argparse
import json
import re
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app.features.qa.pipeline import SYSTEM, prepare  # noqa: E402
from app.kb.queries import db  # noqa: E402
from app.llm.ollama import OllamaLLM  # noqa: E402


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int)
    ap.add_argument("--retrieval-only", action="store_true", help="ne mesure que le contexte, sans LLM (rapide)")
    args = ap.parse_args()
    cases = json.loads((ROOT / "eval" / "questions.json").read_text(encoding="utf-8"))[: args.limit]
    llm = None if args.retrieval_only else OllamaLLM()
    results = []
    with db() as con:
        for c in cases:
            t0 = time.perf_counter()
            p = prepare(con, c["q"], c["continuity"])
            ctx = p.prompt.lower()
            in_ctx = any(e in ctx for e in c["expect"])
            row = {"q": c["q"], "type": c["type"], "context_ok": in_ctx, "entities": [e["name"] for e in p.entities]}
            if llm:
                r = llm.chat([{"role": "user", "content": p.prompt}], system=SYSTEM.format(continuity=c["continuity"]), max_tokens=400)
                ans = r.text.lower()
                row.update(
                    answer_ok=any(e in ans for e in c["expect"]),
                    cited=bool(re.search(r"\[\d+(?:\s*,\s*\d+)*\]", r.text)),
                    answer=r.text.strip()[:300],
                )
            row["seconds"] = round(time.perf_counter() - t0, 1)
            results.append(row)
            flag = "OK " if row.get("answer_ok", in_ctx) else "KO "
            print(f"[{flag}] ctx={'y' if in_ctx else 'n'} {row['seconds']:5.1f}s  {c['q']}  -> {row.get('answer', '')[:110]!r}", flush=True)
    n = len(results)
    summary = {
        "n": n,
        "context_recall": round(sum(r["context_ok"] for r in results) / n, 2),
    }
    if llm:
        summary["answer_accuracy"] = round(sum(r["answer_ok"] for r in results) / n, 2)
        summary["citation_rate"] = round(sum(r["cited"] for r in results) / n, 2)
        summary["avg_seconds"] = round(sum(r["seconds"] for r in results) / n, 1)
    print(json.dumps(summary, indent=1))
    out = ROOT / "eval" / f"results_{time.strftime('%Y%m%d_%H%M')}.json"
    out.write_text(json.dumps({"summary": summary, "results": results}, indent=1, ensure_ascii=False), encoding="utf-8")
    print(f"-> {out}")


if __name__ == "__main__":
    main()
