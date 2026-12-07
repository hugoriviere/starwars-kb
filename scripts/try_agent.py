"""Essai manuel d'un niveau sur une demande, avec confirmation automatique, trace affichée.

    python scripts/try_agent.py 2 "Record that Kanan Jarrus was the master of Ezra Bridger." [--model qwen3:8b] [--decline]
"""
import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "backend"))

from app import config, levels  # noqa: E402
from app.agent import notebook  # noqa: E402
from app.kb.queries import db  # noqa: E402
from app.llm.ollama import OllamaLLM  # noqa: E402

ap = argparse.ArgumentParser()
ap.add_argument("level", type=int)
ap.add_argument("question")
ap.add_argument("--model", default=config.LLM_MODEL)
ap.add_argument("--decline", action="store_true")
a = ap.parse_args()

llm = OllamaLLM(model=a.model)
nb = notebook.connect(config.DATA_DIR / "notebook_try.sqlite")
notebook.reset(nb, "try")
t0 = time.perf_counter()
with db() as con:
    res = levels.run(a.level, a.question, llm=llm, con=con, nb=nb, notebook_id="try")
    while res.status == "awaiting_confirmation":
        print("CONFIRM?", res.pending["description"], "->", "no" if a.decline else "yes")
        res = levels.resume(res, not a.decline, llm=llm, con=con, nb=nb, notebook_id="try")
for s in res.steps:
    s = dict(s)
    s.pop("text", None) if s.get("type") == "llm" and not s.get("text") else None
    print(json.dumps(s, ensure_ascii=False)[:400])
print("\nSTATUS", res.status, "| calls", res.llm_calls, "| tokens", res.input_tokens, "+", res.output_tokens,
      f"| {time.perf_counter() - t0:.0f}s")
print("ANSWER", res.answer)
print("NOTEBOOK", notebook.list_entries(nb, "try"))
