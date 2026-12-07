"""Interface Streamlit : choix du niveau 0-3, réponse, sources citées, coûts, trace, confirmation des actions.

    streamlit run streamlit_app.py

Chaque exécution est tracée dans traces/app_<date>.jsonl.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

import streamlit as st

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / "backend"))

from app import config, levels, trace  # noqa: E402
from app.agent import entities, notebook  # noqa: E402
from app.kb.queries import db  # noqa: E402
from app.llm.ollama import OllamaLLM  # noqa: E402

st.set_page_config(page_title="Star Wars relation investigator", page_icon="✦", layout="wide")


@st.cache_resource
def get_llm(model: str) -> OllamaLLM:
    return OllamaLLM(model=model)


@st.cache_resource
def get_nb():
    return notebook.connect()


ss = st.session_state
ss.setdefault("messages", [])   # {"role", "content", "run": record | None}
ss.setdefault("pending", None)  # RunResult en attente de confirmation

# ----------------------------------------------------------------------------- barre latérale
with st.sidebar:
    st.header("Settings")
    level = st.radio("Level", list(levels.LEVELS), format_func=lambda k: f"{k} · {levels.LEVELS[k]}", index=3)
    st.caption({
        0: "The model answers from memory: no documents, no tools. The baseline to beat.",
        1: "Dense retrieval of 5 Wookieepedia passages, cited answer, abstains when nothing relevant is found.",
        2: "Tool-using agent (bounded loop, 8 steps): entity lookup, relations, paths, passage search, notebook "
           "actions with confirmation.",
        3: "Same agent; its passage search is hybrid (BM25 + dense, RRF) re-ranked by a cross-encoder.",
    }[level])
    model = st.text_input("Ollama model", config.LLM_MODEL)
    nb_id = st.text_input("Notebook", "default", help="Each name is a separate relation notebook.")
    show_trace = st.toggle("Show execution trace", value=True)
    if st.button("New conversation"):
        ss.messages, ss.pending = [], None
        st.rerun()

    st.divider()
    st.subheader("Relation notebook")
    entries = notebook.list_entries(get_nb(), nb_id)
    if entries:
        for e in entries:
            when = f" · {entities.fmt_year(e['at_date'])}" if e["at_date"] is not None else ""
            st.markdown(f"`#{e['id']}` **{e['src_name']}** _{e['relation']}_ **{e['dst_name']}**{when}")
    else:
        st.caption("Empty. Ask the agent (level 2 or 3) to record a relation.")
    if entries and st.button("Clear notebook", type="secondary"):
        notebook.reset(get_nb(), nb_id)
        st.rerun()


def render_run(rec: dict) -> None:
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Level", rec["level"])
    c2.metric("Latency", f"{rec['seconds']:.1f} s")
    c3.metric("Tokens", f"{rec['input_tokens'] + rec['output_tokens']:,}")
    c4.metric("LLM calls", rec["llm_calls"])
    if rec.get("sources"):
        with st.expander(f"Sources ({len(rec['sources'])})"):
            for s in rec["sources"]:
                sec = f" — {s['section']}" if s.get("section") and s["section"] != "Introduction" else ""
                st.markdown(f"**[{s['n']}]** [{s['title']}{sec}]({s['url']})" + (f" · passage #{s['passage_id']}" if s.get("passage_id") else ""))
                st.caption(s["text"][:400])
    if show_trace and rec.get("steps"):
        with st.expander(f"Trace ({len(rec['steps'])} steps) · run {rec['run_id']}"):
            for i, step in enumerate(rec["steps"], 1):
                if step["type"] == "llm":
                    calls = ", ".join(f"{c['name']}({json.dumps(c['arguments'], ensure_ascii=False)})" for c in step.get("tool_calls", []))
                    st.markdown(f"**{i}. LLM** · {step.get('input_tokens', 0)}→{step.get('output_tokens', 0)} tokens · "
                                f"{step.get('seconds', 0)} s" + (f"  \n↳ calls: `{calls}`" if calls else ""))
                elif step["type"] == "tool":
                    icon = "✍️" if step.get("effect") == "write" else ("⚠️" if step.get("error") else "🔧")
                    st.markdown(f"**{i}. {icon} {step['name']}** `{json.dumps(step['arguments'], ensure_ascii=False)}` · {step.get('seconds', 0)} s")
                    st.code(str(step.get("result", ""))[:800], language="json")
                elif step["type"] == "confirmation":
                    st.markdown(f"**{i}. 👤 user {'confirmed' if step['confirmed'] else 'declined'}**: {step['description']}")
                    st.code(json.dumps(step["result"], ensure_ascii=False), language="json")
                elif step["type"] == "retrieval":
                    st.markdown(f"**{i}. 🔎 retrieval** ({step['mode']}) best similarity {step.get('best_similarity')} · "
                                f"passages {step['passage_ids']}" + (f"  \n↳ {step['abstain']}" if step.get("abstain") else ""))


def finish(res: levels.RunResult) -> None:
    rec = res.record()
    trace.write({"source": "app", "notebook_id": nb_id, **rec})
    ss.messages.append({"role": "assistant", "content": res.answer, "run": rec})
    ss.pending = res if res.status == "awaiting_confirmation" else None


# ----------------------------------------------------------------------------- conversation
tab_chat, tab_eval = st.tabs(["Assistant", "Evaluation results"])
with tab_chat:
    st.title("Star Wars relation investigator")
    st.caption("Canon continuity · answers cite Wookieepedia passages · the agent maintains your relation notebook "
               "and never writes without your confirmation.")
    for m in ss.messages:
        with st.chat_message(m["role"]):
            if m.get("error"):
                st.error(m["content"])
            elif m.get("run"):
                with st.container(border=True):   # la réponse générée, bien visible au-dessus des coûts
                    st.caption("Answer")
                    st.markdown(m["content"])
                render_run(m["run"])
            else:
                st.markdown(m["content"])

    if ss.pending is not None:
        p = ss.pending.pending
        with st.container(border=True):
            st.warning(f"**Action awaiting your confirmation**  \n{p['description']}")
            b1, b2, _ = st.columns([1, 1, 4])
            decision = True if b1.button("✅ Confirm", type="primary") else False if b2.button("❌ Decline") else None
        if decision is not None:
            with st.spinner("Resuming the agent…"), db() as con:
                res = levels.resume(ss.pending, decision, llm=get_llm(model), con=con, nb=get_nb(), notebook_id=nb_id)
            ss.messages.append({"role": "user", "content": "✅ Confirmed" if decision else "❌ Declined", "run": None})
            finish(res)
            st.rerun()

    q = st.chat_input("Ask a question, or e.g. “Record that Kanan Jarrus was Ezra Bridger's master”",
                      disabled=ss.pending is not None)
    if q:
        history = [{"role": m["role"], "content": m["content"]} for m in ss.messages[-6:] if m["role"] in ("user", "assistant")]
        ss.messages.append({"role": "user", "content": q, "run": None})
        try:
            with st.spinner(f"Level {level} is working… (local model, this can take a minute)"), db() as con:
                res = levels.run(level, q, llm=get_llm(model), con=con, nb=get_nb(), notebook_id=nb_id,
                                 history=history if level >= 2 else None)
        except Exception as e:  # Ollama arrêté, délai dépassé… : on l'affiche et on le trace au lieu de planter
            msg = f"Level {level} failed: {type(e).__name__}: {e}"
            trace.write({"source": "app", "notebook_id": nb_id, "level": level, "question": q, "status": "error", "error": msg})
            ss.messages.append({"role": "assistant", "content": msg, "run": None, "error": True})
        else:
            finish(res)
        st.rerun()

with tab_eval:
    runs = sorted((ROOT / "results").glob("*/summary.md"), reverse=True)
    if runs:
        # par défaut : le run complet le plus récent (celui qui contient le niveau 0)
        complete = [i for i, p in enumerate(runs) if "| 0 ·" in p.read_text(encoding="utf-8")]
        pick = st.selectbox("Evaluation run", runs, index=complete[0] if complete else 0, format_func=lambda p: p.parent.name)
        st.caption(f"Run `{pick.parent.name}` — reproduce with `python eval.py`")
        st.markdown(pick.read_text(encoding="utf-8"))
    else:
        st.info("No evaluation yet: run `python eval.py`.")
