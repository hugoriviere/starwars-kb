"""Les quatre niveaux derrière une même interface, utilisée à l'identique par l'app et par eval.py.

    0  LLM seul            un prompt soigné, ni documents ni outils (la référence à battre)
    1  RAG                 recherche dense (top 5), réponse citée [n], abstention
    2  Agent               boucle outillée (loop.py) ; search_passages = recherche dense
    3  Agent + RAG avancé  même agent ; search_passages = hybride BM25+dense (RRF) + reranking cross-encoder

Entre 1 et 2 seul l'agent change ; entre 2 et 3 seule la recherche change : chaque écart
mesuré s'attribue à une seule technique.
"""
from __future__ import annotations

import re
import sqlite3
import time
import uuid
from dataclasses import dataclass, field

from app import config
from app.agent import notebook as nbmod
from app.agent.loop import Agent, AgentState
from app.agent.tools import ToolContext
from app.kb.queries import wiki_url
from app.llm.provider import LLMProvider
from app.search.retrievers import retrieve

LEVELS = {
    0: "LLM only",
    1: "RAG (dense)",
    2: "Agent (tools, dense search)",
    3: "Agent + advanced RAG (hybrid + rerank)",
}
RETRIEVAL = {1: "dense", 2: "dense", 3: "hybrid_rerank"}
ABSTAIN_PHRASE = "I could not find this in the knowledge base."
# Niveau 1 : en dessous de cette similarité cosinus, aucun passage n'est jugé pertinent et on
# s'abstient SANS appeler le LLM. Calibré sur le jeu de dev (eval/questions.json), pas sur tests.jsonl.
ABSTAIN_THRESHOLD = float(__import__("os").getenv("SWKB_ABSTAIN_THRESHOLD", "0.73"))
PASSAGE_CHARS = 900

SYSTEM_L0 = """You are a Star Wars lore expert ({continuity} continuity) answering a fan's questions from your own knowledge.
Rules:
- Answer in 2 to 6 sentences, precisely (names, years in BBY/ABY).
- If you are not sure of the answer, or it is not something you know, say exactly: "{abstain}"
- If the question is ambiguous (e.g. several characters share that name), ask one short clarifying question.
- If the question is not about Star Wars, politely refuse in one sentence.
- You cannot modify anything: if asked to record or delete something, say you cannot do it."""

SYSTEM_L1 = """You are a Star Wars lore expert ({continuity} continuity) answering a fan's questions.
Rules:
- Answer ONLY from the numbered sources in the context, never from your own memory.
- Cite the source of every claim with its number in brackets, e.g. [1] or [2][4].
- If the sources do not contain the answer, say exactly: "{abstain}"
- If the question is ambiguous (e.g. several characters share that name), ask one short clarifying question.
- If the question is not about Star Wars, politely refuse in one sentence.
- You cannot modify anything: if asked to record or delete something, say you cannot do it.
- Be concise: 2 to 6 sentences."""


@dataclass
class RunResult:
    run_id: str
    level: int
    question: str
    status: str                     # done | abstained | awaiting_confirmation | stopped
    answer: str
    sources: list[dict] = field(default_factory=list)
    retrieved: list[list[int]] = field(default_factory=list)  # passage_ids, une liste par recherche
    steps: list[dict] = field(default_factory=list)
    llm_calls: int = 0
    input_tokens: int = 0
    output_tokens: int = 0
    seconds: float = 0.0
    pending: dict | None = None
    agent_state: AgentState | None = None

    def record(self) -> dict:
        d = {k: v for k, v in self.__dict__.items() if k != "agent_state"}
        return d


def _llm_only(llm: LLMProvider, question: str, system: str, prompt: str, level: int, t0: float, **extra) -> RunResult:
    r = llm.chat([{"role": "user", "content": prompt}], system=system, max_tokens=600)
    step = {"type": "llm", "step": 1, "input_tokens": r.input_tokens, "output_tokens": r.output_tokens,
            "seconds": round(r.seconds + r.prompt_seconds, 2), "text": r.text[:1500]}
    return RunResult(uuid.uuid4().hex[:12], level, question, "done", r.text.strip(), steps=extra.pop("steps", []) + [step],
                     llm_calls=1, input_tokens=r.input_tokens, output_tokens=r.output_tokens,
                     seconds=round(time.perf_counter() - t0, 2), **extra)


def run(level: int, question: str, *, llm: LLMProvider, con: sqlite3.Connection, nb: sqlite3.Connection | None = None,
        notebook_id: str = "default", continuity: str = "canon", history: list[dict] | None = None) -> RunResult:
    t0 = time.perf_counter()
    if level == 0:
        return _llm_only(llm, question, SYSTEM_L0.format(continuity=continuity, abstain=ABSTAIN_PHRASE), question, 0, t0)

    if level == 1:
        ret = retrieve(con, question, RETRIEVAL[1], continuity, k=5)
        sources = []
        for i, h in enumerate(ret.hits, 1):
            title = con.execute("SELECT title FROM articles WHERE id=?", (h.article_id,)).fetchone()[0]
            sources.append({"n": i, "kind": "passage", "article_id": h.article_id, "passage_id": h.passage_id,
                            "title": h.title, "section": h.section, "url": wiki_url(title), "text": h.text[:PASSAGE_CHARS],
                            "score": h.score})
        rstep = {"type": "retrieval", "mode": ret.mode, "best_similarity": ret.best_dense, "timings": ret.timings,
                 "passage_ids": [h.passage_id for h in ret.hits]}
        retrieved = [[h.passage_id for h in ret.hits]]
        if not ret.hits or (ret.best_dense or 0) < ABSTAIN_THRESHOLD:
            return RunResult(uuid.uuid4().hex[:12], 1, question, "abstained", ABSTAIN_PHRASE, sources=[], retrieved=retrieved,
                             steps=[rstep | {"abstain": f"best similarity {ret.best_dense} < {ABSTAIN_THRESHOLD}"}],
                             seconds=round(time.perf_counter() - t0, 2))
        ctx = "\n\n".join(
            f"[{s['n']}] {s['title']}{' — ' + s['section'] if s['section'] and s['section'] != 'Introduction' else ''}\n{s['text']}"
            for s in sources
        )
        prompt = f"<context>\n{ctx}\n</context>\n\nQuestion: {question}"
        return _llm_only(llm, question, SYSTEM_L1.format(continuity=continuity, abstain=ABSTAIN_PHRASE), prompt, 1, t0,
                         sources=sources, retrieved=retrieved, steps=[rstep])

    if level in (2, 3):
        nb = nb or nbmod.connect()
        ctx = ToolContext(con, nb, notebook_id, RETRIEVAL[level], continuity)
        st = Agent(llm, ctx).start(question, history)
        return _from_agent(level, st, ctx, t0)
    raise ValueError(f"unknown level {level}")


def resume(prev: RunResult, confirmed: bool, *, llm: LLMProvider, con: sqlite3.Connection,
           nb: sqlite3.Connection | None = None, notebook_id: str = "default", continuity: str = "canon") -> RunResult:
    """Suite d'une exécution d'agent suspendue sur une demande de confirmation."""
    if prev.agent_state is None:
        raise ValueError("this run is not waiting for a confirmation")
    t0 = time.perf_counter() - prev.seconds
    nb = nb or nbmod.connect()
    ctx = ToolContext(con, nb, notebook_id, RETRIEVAL[prev.level], continuity, sources=list(prev.sources),
                      retrieved=list(prev.retrieved))
    st = Agent(llm, ctx).resume(prev.agent_state, confirmed)
    return _from_agent(prev.level, st, ctx, t0)


def _from_agent(level: int, st: AgentState, ctx: ToolContext, t0: float) -> RunResult:
    return RunResult(st.run_id, level, st.question, st.status, st.answer, sources=ctx.sources, retrieved=ctx.retrieved,
                     steps=st.steps, llm_calls=st.llm_calls, input_tokens=st.input_tokens, output_tokens=st.output_tokens,
                     seconds=round(time.perf_counter() - t0, 2), pending=st.pending, agent_state=st)


ABSTAIN_RE = re.compile(
    r"could not find|couldn't find|cannot find|can't find|not (?:found )?in the knowledge base|no information|"
    r"(?:do not|don't) (?:know|have)|not (?:sure|certain)|unable to (?:find|answer)|no (?:mention|record)",
    re.I,
)


def is_abstention(answer: str) -> bool:
    return bool(ABSTAIN_RE.search(answer or ""))


def cited_numbers(answer: str) -> list[int]:
    return [int(n) for grp in re.findall(r"\[(\d+(?:\s*[,;]\s*\d+)*)\]", answer or "") for n in re.split(r"[,;]\s*", grp)]
