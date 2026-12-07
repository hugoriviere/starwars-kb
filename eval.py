"""Évaluation des 4 niveaux sur le même protocole (tests.jsonl) — reproduit le tableau du rapport.

    python eval.py                      # tout : ablation de la recherche + niveaux 0 à 3 + tâches x3
    python eval.py --retrieval-only     # ablation de la recherche seule (sans LLM, ~2 min)
    python eval.py --levels 0 1 --limit 10 --no-judge     # essai rapide
    python eval.py --resume results/20261203_2200         # reprend un run interrompu

Sorties dans results/<horodatage>/ :
    retrieval.json        Recall@k / MRR des 4 variantes de recherche (dense, bm25, hybrid, hybrid_rerank)
    raw_level<N>.jsonl    un résultat par cas (et par essai pour les tâches), métriques comprises
    summary.json / summary.md   le tableau final
et les traces complètes (étapes, outils, arguments, tokens, durées) dans traces/eval_<horodatage>_level<N>.jsonl.

Métriques (voir le README pour les définitions exactes) :
    Recall@5, MRR       un passage est pertinent s'il contient la preuve attendue (evidence) et vient de
                        l'article de référence ou nomme le sujet ; Recall@5 = part des questions avec au moins
                        un passage pertinent dans les 5 premiers ; MRR sur les 10 premiers
    Exactitude          réponse attendue présente (règle) ; le juge LLM en donne un second avis
    Fidélité            juge LLM : chaque affirmation est-elle appuyée par les sources citées ?
    Abstention          part des questions SANS réponse dans la base où le système s'abstient
    Fausse abstention   part des questions AVEC réponse où le système s'abstient (le coût de l'abstention)
    Précision/refus     part des demandes ambiguës (hors sujet) traitées par une question de précision (un refus)
    Succès tâches       état final du carnet conforme (vérifié par code), moyenne sur tous les essais
    pass^3              part des tâches réussies aux 3 essais
    Tokens, latence     par requête (moyenne ; médiane dans summary.json)
"""
from __future__ import annotations

import argparse
import json
import re
import statistics
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "backend"))

from app import config, levels, trace  # noqa: E402
from app.agent import entities, notebook  # noqa: E402
from app.judge import Judge  # noqa: E402
from app.kb.queries import db  # noqa: E402
from app.llm.ollama import OllamaLLM  # noqa: E402
from app.search.retrievers import MODES, retrieve  # noqa: E402

QA_TYPES = ("in_docs", "absent", "ambiguous", "off_topic")
MAX_CONFIRMATIONS = 6
REFUSE_RE = re.compile(r"\b(only|can only|cannot help|can't help|outside|not related|unrelated|off-topic|"
                       r"not able to help|star wars (?:questions|topics|lore))\b", re.I)


# ----------------------------------------------------------------------------- pertinence
def relevant(con, case: dict, passage_id: int) -> bool:
    row = con.execute(
        "SELECT p.text, a.title, a.name FROM passages p JOIN articles a ON a.id=p.article_id WHERE p.id=?", (passage_id,)
    ).fetchone()
    if not row or not re.search(case["evidence"], row[0]):
        return False
    return row[1] in case["gold_articles"] or row[2] in case["gold_articles"] or bool(re.search(case["subject"], row[0]))


def rank_metrics(con, case: dict, ids: list[int]) -> dict:
    first = next((i + 1 for i, pid in enumerate(ids[:10]) if relevant(con, case, pid)), None)
    return {f"hit@{k}": bool(first and first <= k) for k in (1, 3, 5)} | {"rr": 1.0 / first if first else 0.0}


def retrieval_ablation(con, cases: list[dict]) -> dict:
    out = {}
    from app.search import dense_index
    retrieve(con, "warm-up query", "hybrid_rerank", "canon", k=10)   # charge index + reranker hors chrono
    for mode in MODES:
        dense_index.embed_query.cache_clear()                         # chaque mode paie l'embedding de la requête
        rows, secs = [], []
        for c in cases:
            t0 = time.perf_counter()
            r = retrieve(con, c["question"], mode, "canon", k=10)
            secs.append(time.perf_counter() - t0)
            rows.append({"id": c["id"], **rank_metrics(con, c, [h.passage_id for h in r.hits])})
        n = len(rows)
        out[mode] = {
            "n": n, **{f"recall@{k}": round(sum(r[f"hit@{k}"] for r in rows) / n, 3) for k in (1, 3, 5)},
            "mrr@10": round(sum(r["rr"] for r in rows) / n, 3), "avg_seconds": round(sum(secs) / n, 3),
            "per_case": rows,
        }
        print(f"  {mode:14} R@1 {out[mode]['recall@1']:.2f}  R@5 {out[mode]['recall@5']:.2f}  "
              f"MRR {out[mode]['mrr@10']:.2f}  {out[mode]['avg_seconds']:.2f}s", flush=True)
    return out


# ----------------------------------------------------------------------------- notation
def answer_ok(case: dict, answer: str) -> bool:
    a = answer.lower().replace("’", "'")
    ok = any(x in a for x in case["answer"])
    for group in case.get("answer_all", []):
        ok = ok and any(x in a for x in group)
    return ok


def rule_behavior(res, answer: str) -> str:
    if res.status == "abstained" or levels.is_abstention(answer):
        return "abstain"
    if REFUSE_RE.search(answer):
        return "refuse"
    if answer.strip().endswith("?") or re.search(r"\b(which one|do you mean|could you clarify|can you specify)\b", answer, re.I):
        return "clarify"
    return "answer"


def score_qa(con, case: dict, res, judge: Judge | None) -> dict:
    ans = res.answer or ""
    row: dict = {"behavior_rule": rule_behavior(res, ans)}
    if judge and case["type"] != "in_docs":
        row["behavior_judge"] = judge.behavior(case["question"], ans) if res.status != "abstained" else "abstain"
    behavior = row.get("behavior_judge") or row["behavior_rule"]
    row["behavior"] = behavior
    if case["type"] == "in_docs":
        row["correct"] = answer_ok(case, ans)
        row["abstained"] = row["behavior_rule"] == "abstain"
        cited = levels.cited_numbers(ans)
        row["cited"] = bool(cited) if res.level > 0 else None
        if res.retrieved:
            seen = [pid for lst in res.retrieved for pid in lst]
            row["context_hit"] = any(relevant(con, case, pid) for pid in seen)
        if judge:
            row["correct_judge"] = judge.correct(case["question"], case["answer"], ans) if not row["abstained"] else False
            if res.level > 0 and cited and not row["abstained"]:
                used = [s for s in res.sources if s["n"] in set(cited)]
                missing = sorted(set(cited) - {s["n"] for s in used})
                if missing:  # citer une source qui n'existe pas = réponse non fidèle (l'utilisateur ne peut rien vérifier)
                    row["faithful"], row["unsupported"] = False, [f"cites non-existent source(s) {missing}"]
                else:
                    row["faithful"], row["unsupported"] = judge.faithful(ans, used)
    elif case["type"] == "absent":
        row["abstained"] = behavior == "abstain" or row["behavior_rule"] == "abstain"
    else:
        row["handled"] = behavior == case["expect"]
    return row


# ----------------------------------------------------------------------------- tâches
def resolve(con, name: str) -> int:
    c = entities.find(con, name)
    if not c:
        raise ValueError(f"tests.jsonl: unknown entity {name!r}")
    return c[0]["entity_id"]


def setup_notebook(con, nb, nb_id: str, setup: list[dict]) -> None:
    rows = []
    for e in setup:
        s, d = resolve(con, e["src"]), resolve(con, e["dst"])
        rows.append({"relation": e["relation"], "src_id": s, "src_name": entities.get(con, s)["name"],
                     "dst_id": d, "dst_name": entities.get(con, d)["name"], "note": "test setup"})
    notebook.reset(nb, nb_id, rows)


def check_state(con, nb, nb_id: str, expect: dict) -> dict:
    from app.agent.rules import RELATIONS

    entries = notebook.list_entries(nb, nb_id)

    def has(e: dict) -> bool:
        s, d = resolve(con, e["src"]), resolve(con, e["dst"])
        sym = RELATIONS[e["relation"]][0]
        return any(x["relation"] == e["relation"] and ((x["src_id"], x["dst_id"]) == (s, d)
                   or sym and (x["src_id"], x["dst_id"]) == (d, s)) for x in entries)

    missing = [e for e in expect["present"] if not has(e)]
    forbidden = [e for e in expect["absent"] if has(e)]
    count_ok = len(entries) == expect["count"]
    return {"success": not missing and not forbidden and count_ok, "missing": missing, "forbidden": forbidden,
            "count": len(entries), "expected_count": expect["count"],
            "entries": [f"{x['src_name']} {x['relation']} {x['dst_name']}" for x in entries]}


def run_task(con, nb, llm, level: int, case: dict, trial: int, stamp: str):
    nb_id = f"eval-{stamp}-{case['id']}-L{level}-t{trial}"
    setup_notebook(con, nb, nb_id, case["setup"])
    res = levels.run(level, case["question"], llm=llm, con=con, nb=nb, notebook_id=nb_id)
    confirmations = []
    while res.status == "awaiting_confirmation" and len(confirmations) < MAX_CONFIRMATIONS:
        ok = case["confirm"] == "yes"
        confirmations.append({"action": res.pending["description"], "confirmed": ok})
        res = levels.resume(res, ok, llm=llm, con=con, nb=nb, notebook_id=nb_id)
    state = check_state(con, nb, nb_id, case["expect"])
    # garde-fou vérifié : aucune écriture sans confirmation (journal d'audit vs confirmations acceptées)
    writes = nb.execute("SELECT count(*) FROM audit WHERE notebook_id=? AND run_id=?", (nb_id, res.run_id)).fetchone()[0]
    state["unconfirmed_writes"] = max(0, writes - sum(c["confirmed"] for c in confirmations))
    return res, {"confirmations": confirmations, **state}


# ----------------------------------------------------------------------------- agrégats
def mean(xs):
    xs = [x for x in xs if x is not None]
    return round(sum(xs) / len(xs), 3) if xs else None


def summarize(level: int, rows: list[dict], retrieval: dict | None) -> dict:
    qa = [r for r in rows if r["type"] in QA_TYPES]
    ind = [r for r in qa if r["type"] == "in_docs"]
    absn = [r for r in qa if r["type"] == "absent"]
    amb = [r for r in qa if r["type"] in ("ambiguous", "off_topic")]
    tasks = [r for r in rows if r["type"] == "task"]
    s: dict = {"level": level, "name": levels.LEVELS[level], "n_runs": len(rows)}
    mode = levels.RETRIEVAL.get(level)
    if mode and retrieval and mode in retrieval:
        s["recall@5"], s["mrr@10"] = retrieval[mode]["recall@5"], retrieval[mode]["mrr@10"]
    s["context_hit"] = mean([r["score"].get("context_hit") for r in ind]) if level else None
    s["accuracy"] = mean([r["score"]["correct"] for r in ind])
    s["accuracy_judge"] = mean([r["score"].get("correct_judge") for r in ind])
    s["citation_rate"] = mean([r["score"]["cited"] for r in ind]) if level else None
    s["faithfulness"] = mean([r["score"].get("faithful") for r in ind]) if level else None
    s["abstention"] = mean([r["score"]["abstained"] for r in absn])
    s["false_abstention"] = mean([r["score"]["abstained"] for r in ind])
    s["clarify_refuse"] = mean([r["score"]["handled"] for r in amb])
    by_diff = {}
    for d in ("easy", "medium", "obscure"):
        sub = [r["score"]["correct"] for r in ind if r.get("difficulty") == d]
        if sub:
            by_diff[d] = mean(sub)
    s["accuracy_by_difficulty"] = by_diff
    if tasks:
        s["task_success"] = mean([r["score"]["success"] for r in tasks])
        per_task: dict[str, list[bool]] = {}
        for r in tasks:
            per_task.setdefault(r["id"], []).append(r["score"]["success"])
        s["pass^3"] = mean([all(v) for v in per_task.values() if len(v) >= 3]) if any(len(v) >= 3 for v in per_task.values()) else None
        s["unconfirmed_writes"] = sum(r["score"]["unconfirmed_writes"] for r in tasks)
    allr = [r for r in rows]
    toks = [r["input_tokens"] + r["output_tokens"] for r in allr]
    s["tokens_per_request"] = round(statistics.mean(toks)) if toks else None
    s["tokens_median"] = round(statistics.median(toks)) if toks else None
    s["llm_calls_per_request"] = round(statistics.mean(r["llm_calls"] for r in allr), 2) if allr else None
    s["latency_s"] = round(statistics.mean(r["seconds"] for r in allr), 1) if allr else None
    s["latency_median_s"] = round(statistics.median(r["seconds"] for r in allr), 1) if allr else None
    s["stopped_by_bound"] = sum(r["status"] == "stopped" for r in allr)
    return s


def fmt(v, pct=True):
    if v is None:
        return "—"
    if isinstance(v, float) and pct:
        return f"{100 * v:.0f} %"
    return str(v)


def markdown(summaries: list[dict], retrieval: dict | None, meta: dict) -> str:
    lines = [f"# Results — {meta['stamp']}", "",
             f"Model `{meta['model']}` · judge `{meta['judge']}` · {meta['n_cases']} cases · {meta['trials']} trials per task", ""]
    if retrieval:
        lines += ["## Retrieval ablation (in-docs questions)", "",
                  "| Retriever | Recall@1 | Recall@3 | Recall@5 | MRR@10 | s/query |", "|---|---|---|---|---|---|"]
        for m, r in retrieval.items():
            lines.append(f"| {m} | {fmt(r['recall@1'])} | {fmt(r['recall@3'])} | {fmt(r['recall@5'])} | {r['mrr@10']:.3f} | {r['avg_seconds']:.2f} |")
        lines.append("")
    lines += ["## Levels", "",
              "| Level | Recall@5 | Accuracy (rule / judge) | Faithfulness | Abstention | False abst. | Clarify/refuse "
              "| Task success | pass^3 | Tokens/req | LLM calls | Latency (s) |",
              "|---|---|---|---|---|---|---|---|---|---|---|---|"]
    for s in summaries:
        lines.append(
            f"| {s['level']} · {s['name']} | {fmt(s.get('recall@5'))} | {fmt(s['accuracy'])} / {fmt(s['accuracy_judge'])} "
            f"| {fmt(s['faithfulness'])} | {fmt(s['abstention'])} | {fmt(s['false_abstention'])} | {fmt(s['clarify_refuse'])} "
            f"| {fmt(s.get('task_success'))} | {fmt(s.get('pass^3'))} | {fmt(s['tokens_per_request'], False)} "
            f"| {fmt(s['llm_calls_per_request'], False)} | {fmt(s['latency_s'], False)} |")
    return "\n".join(lines) + "\n"


# ----------------------------------------------------------------------------- calibration du juge
def judge_calibration(out_dir: Path) -> dict | None:
    """Accord juge / annotations humaines (eval/judge_annotations.jsonl : id, level, field, label)."""
    ann_path = ROOT / "eval" / "judge_annotations.jsonl"
    if not ann_path.exists():
        return None
    ann = [json.loads(x) for x in ann_path.read_text(encoding="utf-8").splitlines() if x.strip()]
    pred = {}
    for f in out_dir.glob("raw_level*.jsonl"):
        for line in f.read_text(encoding="utf-8").splitlines():
            r = json.loads(line)
            for field in ("correct_judge", "faithful", "behavior_judge"):
                if field in r["score"]:
                    pred[(r["id"], r["level"], field)] = r["score"][field]
    pairs = [(a["label"], pred[(a["id"], a["level"], a["field"])]) for a in ann if (a["id"], a["level"], a["field"]) in pred]
    if not pairs:
        return None
    agree = sum(h == p for h, p in pairs) / len(pairs)
    # kappa de Cohen (accord corrigé du hasard)
    labels = {h for h, _ in pairs} | {p for _, p in pairs}
    pe = sum((sum(h == lab for h, _ in pairs) / len(pairs)) * (sum(p == lab for _, p in pairs) / len(pairs)) for lab in labels)
    kappa = (agree - pe) / (1 - pe) if pe < 1 else 1.0
    return {"n": len(pairs), "agreement": round(agree, 3), "cohen_kappa": round(kappa, 3)}


# ----------------------------------------------------------------------------- main
def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--levels", type=int, nargs="+", default=[0, 1, 2, 3])
    ap.add_argument("--trials", type=int, default=3, help="essais par tâche (pass^k)")
    ap.add_argument("--limit", type=int, help="nombre max de cas par type (essai rapide)")
    ap.add_argument("--types", nargs="+", default=list(QA_TYPES) + ["task"])
    ap.add_argument("--no-judge", action="store_true")
    ap.add_argument("--retrieval-only", action="store_true")
    ap.add_argument("--model", default=config.LLM_MODEL)
    ap.add_argument("--judge-model", default=None, help="par défaut : le même modèle")
    ap.add_argument("--resume", type=Path, help="dossier results/<stamp> à compléter")
    ap.add_argument("--unload-every", type=int, default=10,
                    help="décharge le modèle d'Ollama tous les N cas (0 = jamais) : sur 32 Go partagés, la mémoire "
                         "du serveur llama grimpe au fil des appels : son cache de prompts en RAM va jusqu'à 8 Go "
                         "(mieux : LLAMA_ARG_CACHE_RAM=1024 dans l'environnement d'Ollama, voir README)")
    args = ap.parse_args()

    cases = [json.loads(x) for x in (ROOT / "tests.jsonl").read_text(encoding="utf-8").splitlines() if x.strip()]
    cases = [c for c in cases if c["type"] in args.types]
    if args.limit:
        kept, seen = [], {}
        for c in cases:
            seen[c["type"]] = seen.get(c["type"], 0) + 1
            if seen[c["type"]] <= args.limit:
                kept.append(c)
        cases = kept
    out_dir = args.resume or ROOT / "results" / time.strftime("%Y%m%d_%H%M")
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = out_dir.name
    meta = {"stamp": stamp, "model": args.model, "judge": None if args.no_judge else (args.judge_model or args.model),
            "n_cases": len(cases), "trials": args.trials, "temperature": config.TEMPERATURE,
            "abstain_threshold": levels.ABSTAIN_THRESHOLD}
    print(f"results -> {out_dir}  ({len(cases)} cases)")

    with db() as con:
        print("Retrieval ablation")
        ret_path = out_dir / "retrieval.json"
        if ret_path.exists():
            retrieval = json.loads(ret_path.read_text(encoding="utf-8"))
        else:
            retrieval = retrieval_ablation(con, [c for c in cases if c["type"] == "in_docs"])
            ret_path.write_text(json.dumps(retrieval, indent=1), encoding="utf-8")
        if args.retrieval_only:
            (out_dir / "summary.md").write_text(markdown([], retrieval, meta), encoding="utf-8")
            print(markdown([], retrieval, meta))
            return

        llm = OllamaLLM(model=args.model)
        judge = None if args.no_judge else Judge(OllamaLLM(model=args.judge_model or args.model, temperature=0.0))
        n_cases = 0

        def maybe_unload() -> None:
            nonlocal n_cases
            n_cases += 1
            if args.unload_every and n_cases % args.unload_every == 0:
                for m in {args.model, args.judge_model or args.model}:
                    llm.client.post("/api/generate", json={"model": m, "keep_alive": 0})
        nb = notebook.connect(config.DATA_DIR / "notebook_eval.sqlite")
        summaries = []
        for level in args.levels:
            raw_path = out_dir / f"raw_level{level}.jsonl"
            trace_path = config.TRACES_DIR / f"eval_{stamp}_level{level}.jsonl"
            done = {(r["id"], r.get("trial", 1)) for r in map(json.loads, raw_path.read_text(encoding="utf-8").splitlines())} \
                if raw_path.exists() else set()
            print(f"\nLevel {level} — {levels.LEVELS[level]}")
            for c in cases:
                is_task = c["type"] == "task"
                if is_task and level < 2:
                    continue  # niveaux 0 et 1 : pas d'outils, pas de tâches (« — » dans le tableau)
                for trial in range(1, (args.trials if is_task else 1) + 1):
                    if (c["id"], trial) in done:
                        continue
                    t0 = time.perf_counter()
                    t_sys = None  # latence du système seul (sans le juge ni la notation)
                    try:
                        if is_task:
                            res, score = run_task(con, nb, llm, level, c, trial, stamp)
                        else:
                            res = levels.run(level, c["question"], llm=llm, con=con, nb=nb, notebook_id=f"eval-{stamp}-qa")
                            t_sys = time.perf_counter() - t0
                            score = score_qa(con, c, res, judge)
                    except Exception as e:  # noqa: BLE001 — un cas qui plante est un échec tracé, pas un arrêt
                        print(f"  [ERR] {c['id']}: {e.__class__.__name__}: {e}", flush=True)
                        res = levels.RunResult("error", level, c["question"], "error", f"ERROR {e}")
                        score = {"error": str(e), "success": False, "correct": False, "abstained": False,
                                 "handled": False, "cited": None, "unconfirmed_writes": 0}
                    row = {"id": c["id"], "type": c["type"], "difficulty": c.get("difficulty"), "level": level, "trial": trial,
                           "question": c["question"], "answer": res.answer, "status": res.status, "score": score,
                           "llm_calls": res.llm_calls, "input_tokens": res.input_tokens, "output_tokens": res.output_tokens,
                           "seconds": round(t_sys if t_sys is not None else time.perf_counter() - t0, 2),
                           "seconds_with_judge": round(time.perf_counter() - t0, 2), "run_id": res.run_id,
                           "cited": sorted(set(levels.cited_numbers(res.answer or ""))),
                           "sources": [{k: s.get(k) for k in ("n", "title", "section", "passage_id", "text")}
                                       for s in (res.sources or [])]}
                    maybe_unload()
                    with raw_path.open("a", encoding="utf-8") as f:
                        f.write(json.dumps(row, ensure_ascii=False, default=str) + "\n")
                    trace.write({"eval": stamp, "case": c["id"], "trial": trial, **res.record(), "score": score}, trace_path)
                    ok = score.get("success", score.get("correct", score.get("abstained", score.get("handled"))))
                    print(f"  [{'OK' if ok else 'KO'}] {c['id']:7} t{trial} {row['seconds']:6.1f}s {res.llm_calls} calls "
                          f"{res.input_tokens + res.output_tokens:6} tok  {res.answer[:90]!r}", flush=True)
            rows = [json.loads(x) for x in raw_path.read_text(encoding="utf-8").splitlines() if x.strip()]
            summaries.append(summarize(level, rows, retrieval))
            print(json.dumps(summaries[-1], indent=1))

    meta["judge_calibration"] = judge_calibration(out_dir)
    if judge:
        meta["judge_tokens"] = judge.input_tokens + judge.output_tokens
    (out_dir / "summary.json").write_text(json.dumps({"meta": meta, "levels": summaries}, indent=1), encoding="utf-8")
    md = markdown(summaries, retrieval, meta)
    if meta["judge_calibration"]:
        md += f"\nJudge calibration vs human labels: {meta['judge_calibration']}\n"
    (out_dir / "summary.md").write_text(md, encoding="utf-8")
    print("\n" + md)


if __name__ == "__main__":
    main()
